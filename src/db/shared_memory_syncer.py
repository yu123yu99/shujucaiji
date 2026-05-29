import os
import time
from typing import List, Tuple
from multiprocessing.shared_memory import SharedMemory
from src.config.config_manager import ConfigManager

class FileLock:
    """
    基于进程 PID 及租约绝对时间戳 (Lock Leasing with Expiry) 构筑的跨进程自愈互斥锁。
    提供毫秒级自旋微等待、进程存活双重拦截，从物理层面根除高并发死锁的死穴。
    """
    def __init__(self, lock_file: str, lease_duration: float = 5.0):
        self.lock_file = lock_file
        self.lease_duration = lease_duration
        self.fd = None

    def _is_process_alive(self, pid: int) -> bool:
        """
        跨平台探测持有锁的进程是否在操作系统中依然存活
        """
        if pid <= 0:
            return False
        try:
            # 跨平台发送 0 号空信号判定进程生命期
            os.kill(pid, 0)
            return True
        except (ProcessLookupError, OSError):
            return False

    def _check_and_heal_stale_lock(self) -> None:
        """
        通过解析租约与 PID，自动执行死锁拦截与物理锁自愈
        """
        if not os.path.exists(self.lock_file):
            return

        try:
            # 读取锁内容: pid:lease_expire_time
            with open(self.lock_file, "r", encoding="utf-8") as f:
                content = f.read().strip()
            
            if ":" in content:
                parts = content.split(":")
                lock_pid = int(parts[0])
                expire_time = float(parts[1])
                
                # 判定: 1. 租约过期; 2. 进程早已意外崩溃死亡
                is_expired = time.time() > expire_time
                is_dead = not self._is_process_alive(lock_pid)
                
                if is_expired or is_dead:
                    reason = "lease expired" if is_expired else "holding process deceased"
                    print(f"[FileLock Warning] Stale lock detected (Reason: {reason}, PID: {lock_pid}). Auto-healing lock file.")
                    if os.path.exists(self.lock_file):
                        os.remove(self.lock_file)
            else:
                # 兼容老版本，降级为物理修改时间判定 (10秒超时)
                mtime = os.path.getmtime(self.lock_file)
                if time.time() - mtime > 10.0:
                    print("[FileLock Warning] Corrupted/Legacy lock file detected. Removing for recovery.")
                    if os.path.exists(self.lock_file):
                        os.remove(self.lock_file)
        except Exception as e:
            print(f"[FileLock Error] Exception occurred during lease diagnosis: {e}")

    def __enter__(self):
        start_time = time.time()
        
        while True:
            # 1. 每次自旋前，尝试进行自愈校验，拦截任何死锁遗留
            self._check_and_heal_stale_lock()

            try:
                # x 模式：排他独占式创建文件
                self.fd = open(self.lock_file, "x")
                
                # 2. 夺锁成功，写入当前进程 PID 及未来租约失效时间戳，实现租约锁定
                lease_expire = time.time() + self.lease_duration
                self.fd.write(f"{os.getpid()}:{lease_expire}")
                self.fd.flush()
                break
            except FileExistsError:
                # 3. 5秒内循环尝试夺锁，超时抛出异常防止系统无限阻塞挂起
                if time.time() - start_time > 5.0:
                    raise RuntimeError("Obtaining Shared Memory Lease Lock timed out under high concurrency.")
                time.sleep(0.005)  # 5毫秒自旋微等待，保证 CPU 零空耗与极速并发响应
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        if self.fd:
            try:
                self.fd.close()
            except Exception:
                pass
            try:
                if os.path.exists(self.lock_file):
                    os.remove(self.lock_file)
            except Exception:
                pass



class SharedMemorySyncer:
    """
    基于 SharedMemory + Ring Buffer 架构实现的跨进程 BK-Tree 指纹同步器。
    在 Redis 连接丢失并平滑降级时启用，确保多 Uvicorn Worker 进程间哈希无缝同步。
    """
    def __init__(self, config_manager: ConfigManager):
        self.config = config_manager
        
        # 参数从全局配置读取，杜绝硬编码
        self.shm_name = self.config.get("database.shared_memory_name", "shujucaiji_bktree_shared")
        self.shm_size = int(self.config.get("database.shared_memory_size", 1048576))  # 默认 1MB
        self.lock_file = self.config.get("database.shared_memory_lock_file", "data/locks/shared_memory.lock")
        self.lock_lease_seconds = float(self.config.get("database.shm_lock_lease_seconds", 5.0))
        
        self.shm = None
        self._init_shared_memory()

    def _init_shared_memory(self):
        try:
            # 尝试创建新的共享内存块
            self.shm = SharedMemory(name=self.shm_name, create=True, size=self.shm_size)
            # 初始化前 4 字节为 total_count = 0
            self.shm.buf[0:4] = (0).to_bytes(4, byteorder='big')
            print(f"[SharedMemory] Created new shared memory block '{self.shm_name}' (Size: {self.shm_size} bytes).")
        except FileExistsError:
            # 说明已经由另一个 Worker 进程创建成功，直接附着
            try:
                self.shm = SharedMemory(name=self.shm_name)
                print(f"[SharedMemory] Attached to existing shared memory block '{self.shm_name}'.")
            except Exception as e:
                print(f"[SharedMemory ERROR] Failed to attach to shared memory block: {e}")

    def push_record(self, image_id: int, image_hash: str) -> None:
        """
        向共享内存中原子追加一条指纹记录。
        当写入超过最大容量时，采用 Ring Buffer 环形覆写机制，保证内存永远不溢出。
        """
        if not self.shm:
            return
        if not image_hash or len(image_hash) != 16:
            return

        os.makedirs(os.path.dirname(self.lock_file), exist_ok=True)
        
        try:
            with FileLock(self.lock_file, lease_duration=self.lock_lease_seconds):
                # 1. 读取当前的记录总数
                total_count = int.from_bytes(self.shm.buf[0:4], byteorder='big')
                
                max_records = (self.shm_size - 4) // 24
                if total_count >= max_records:
                    # 覆写位置计算
                    write_index = total_count % max_records
                else:
                    write_index = total_count
                
                # 计算内存地址偏置
                offset = 4 + write_index * 24
                
                # 2. 转换数据
                id_bytes = image_id.to_bytes(8, byteorder='big')
                try:
                    hash_bytes = bytes.fromhex(image_hash)
                except ValueError:
                    return  # 非法哈希
                
                # 3. 写入数据缓冲区
                self.shm.buf[offset : offset + 8] = id_bytes
                self.shm.buf[offset + 8 : offset + 24] = hash_bytes
                
                # 4. 更新递增记录数并写入头部
                new_count = total_count + 1
                self.shm.buf[0:4] = new_count.to_bytes(4, byteorder='big')
        except Exception as e:
            print(f"[SharedMemory ERROR] Failed to push record to shared memory: {e}")

    def pull_records(self, synced_count: int) -> List[Tuple[int, str]]:
        """
        拉取自 synced_count 之后的新增指纹记录。
        无锁读取机制设计，毫秒级快速返回，杜绝主进程阻塞。
        """
        if not self.shm:
            return []
            
        try:
            # 1. 读当前总计记录数
            total_count = int.from_bytes(self.shm.buf[0:4], byteorder='big')
            if total_count <= synced_count:
                return []
                
            max_records = (self.shm_size - 4) // 24
            
            # 2. 越界校正：如果差值大于最大环形大小，说明有覆写丢失，进行校正
            start_count = synced_count
            if total_count - synced_count > max_records:
                start_count = total_count - max_records
                
            records = []
            for i in range(start_count, total_count):
                index = i % max_records
                offset = 4 + index * 24
                
                # 拷贝缓冲切片以防竞态干扰
                id_bytes = bytes(self.shm.buf[offset : offset + 8])
                hash_bytes = bytes(self.shm.buf[offset + 8 : offset + 24])
                
                rec_id = int.from_bytes(id_bytes, byteorder='big')
                rec_hash = hash_bytes.hex()
                records.append((rec_id, rec_hash))
                
            return records
        except Exception as e:
            print(f"[SharedMemory ERROR] Failed to pull records from shared memory: {e}")
            return []

    def close(self):
        """解开本进程的共享内存句柄附着"""
        if self.shm:
            try:
                self.shm.close()
            except Exception:
                pass
