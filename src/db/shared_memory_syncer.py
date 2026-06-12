import os
import sys
import time
from typing import List, Tuple
from multiprocessing.shared_memory import SharedMemory
from src.config.config_manager import ConfigManager

class FileLock:
    """
    基于进程 PID 及租约绝对时间戳 (Lock Leasing with Expiry) 构筑的跨进程自愈互斥锁。
    提供毫秒级自旋微等待、进程存活双重拦截，从物理层面根除高并发死锁的死穴。
    Windows 下自适应升级为内核级 Named Mutex（无物理文件残留，防高并发 PermissionError），其他系统降级为文件租约自愈锁。
    """
    def __init__(self, lock_file: str, lease_duration: float = 5.0):
        self.lock_file = lock_file
        self.lease_duration = lease_duration
        self.fd = None
        self.is_windows = (sys.platform == "win32")
        self.win_mutex_handle = None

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
        通过解析租约与 PID，自动执行死锁拦截与物理锁自愈（仅在非Windows平台使用）
        """
        if self.is_windows:
            return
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
        if self.is_windows:
            # Windows Named Mutex 流程
            import ctypes
            # 将路径转化为合法的互斥体名字 (Local\ 前缀确保 Session 互斥且不留物理文件)
            mutex_name = "Local\\Shujucaiji_SHM_Lock_" + self.lock_file.replace("\\", "_").replace("/", "_").replace(":", "_")
            kernel32 = ctypes.windll.kernel32
            # 1. 创建或打开互斥体
            self.win_mutex_handle = kernel32.CreateMutexW(None, False, mutex_name)
            if not self.win_mutex_handle:
                raise RuntimeError(f"Failed to create Windows Named Mutex: {mutex_name}")

            # 2. 等待互斥体信号 (支持毫秒级超时，超时时长从 lease_duration 获得，默认5秒)
            timeout_ms = int(self.lease_duration * 1000)
            res = kernel32.WaitForSingleObject(self.win_mutex_handle, timeout_ms)

            # WAIT_OBJECT_0 = 0x00000000; WAIT_ABANDONED = 0x00000080; WAIT_TIMEOUT = 0x00000102
            if res == 0x00000102:
                kernel32.CloseHandle(self.win_mutex_handle)
                self.win_mutex_handle = None
                raise RuntimeError("Obtaining Windows Mutex Lock timed out under high concurrency.")
            elif res in (0x00000000, 0x00000080):
                # 成功获得锁 (WAIT_ABANDONED 说明前一个持锁进程非正常崩溃，内核自动回收并交接给本进程，完成秒级自愈)
                return self
            else:
                kernel32.CloseHandle(self.win_mutex_handle)
                self.win_mutex_handle = None
                raise RuntimeError(f"Failed to acquire Windows Mutex Lock, error code: {res}")
        else:
            # 非 Windows 系统的文件租约锁流程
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
                    # 3. 租约时间内循环尝试夺锁，超时抛出异常防止系统无限阻塞挂起
                    if time.time() - start_time > self.lease_duration:
                        raise RuntimeError("Obtaining Shared Memory Lease Lock timed out under high concurrency.")
                    time.sleep(0.005)  # 5毫秒自旋微等待，保证 CPU 零空耗与极速并发响应
            return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        if self.is_windows:
            if self.win_mutex_handle:
                import ctypes
                kernel32 = ctypes.windll.kernel32
                kernel32.ReleaseMutex(self.win_mutex_handle)
                kernel32.CloseHandle(self.win_mutex_handle)
                self.win_mutex_handle = None
        else:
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
            # 初始化前 4 字节为 total_count = 0，4 到 8 字节为 seq_version = 0 (Seqlock 顺序锁版本号)
            self.shm.buf[0:4] = (0).to_bytes(4, byteorder='big')
            self.shm.buf[4:8] = (0).to_bytes(4, byteorder='big')
            print(f"[SharedMemory] Created new shared memory block '{self.shm_name}' (Size: {self.shm_size} bytes, Seqlock enabled).")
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
        在高并发下，通过 Seqlock（顺序锁）机制确保读进程绝对不脏读。
        """
        if not self.shm:
            return
        if not image_hash or len(image_hash) != 16:
            return

        os.makedirs(os.path.dirname(self.lock_file), exist_ok=True)

        try:
            with FileLock(self.lock_file, lease_duration=self.lock_lease_seconds):
                # 1. 读取当前的记录总数和当前版本号
                total_count = int.from_bytes(self.shm.buf[0:4], byteorder='big')
                seq_ver = int.from_bytes(self.shm.buf[4:8], byteorder='big')

                # 💥 顺序锁写入流程 1: 使版本号变为奇数，通知拉取进程“当前正在写”
                self.shm.buf[4:8] = (seq_ver + 1).to_bytes(4, byteorder='big')

                max_records = (self.shm_size - 8) // 24
                if total_count >= max_records:
                    # 覆写位置计算
                    write_index = total_count % max_records
                else:
                    write_index = total_count

                # 计算内存地址偏置，避开前 8 字节的控制头部 (total_count + seq_version)
                offset = 8 + write_index * 24

                # 2. 转换数据
                id_bytes = image_id.to_bytes(8, byteorder='big')
                try:
                    hash_bytes = bytes.fromhex(image_hash)
                except ValueError:
                    # 夺锁失败/退出前，必须恢复版本号为偶数，防锁挂起
                    self.shm.buf[4:8] = (seq_ver).to_bytes(4, byteorder='big')
                    return  # 非法哈希

                # 3. 写入数据缓冲区
                self.shm.buf[offset : offset + 8] = id_bytes
                self.shm.buf[offset + 8 : offset + 24] = hash_bytes

                # 4. 更新递增记录数并写入头部
                new_count = total_count + 1
                self.shm.buf[0:4] = new_count.to_bytes(4, byteorder='big')

                # 💥 顺序锁写入流程 2: 写完后将版本号加1（变为偶数），标记写入已闭合
                self.shm.buf[4:8] = (seq_ver + 2).to_bytes(4, byteorder='big')
        except Exception as e:
            print(f"[SharedMemory ERROR] Failed to push record to shared memory: {e}")

    def pull_records(self, synced_count: int) -> List[Tuple[int, str]]:
        """
        拉取自 synced_count 之后的新增指纹记录。
        无锁读取机制设计，毫秒级快速返回，杜绝主进程阻塞。
        通过 Seqlock 顺序自旋校验与一致性二次判定防止脏读。
        """
        if not self.shm:
            return []

        try:
            # 1. 读当前总计记录数
            total_count = int.from_bytes(self.shm.buf[0:4], byteorder='big')
            if total_count <= synced_count:
                return []

            max_records = (self.shm_size - 8) // 24

            # 2. 越界校正：如果差值大于最大环形大小，说明有覆写丢失，进行校正
            start_count = synced_count
            if total_count - synced_count > max_records:
                start_count = total_count - max_records

            records = []
            for i in range(start_count, total_count):
                index = i % max_records
                offset = 8 + index * 24

                retries = 0
                while True:
                    # 读取开始时的版本号
                    v1 = int.from_bytes(self.shm.buf[4:8], byteorder='big')
                    if v1 % 2 != 0:
                        # 正在写入中，短暂等待后重试自旋
                        time.sleep(0.0001)
                        retries += 1
                        if retries > 100:
                            break # 防死锁，跳出读取该记录
                        continue

                    # 拷贝缓冲切片以防竞态干扰
                    id_bytes = bytes(self.shm.buf[offset : offset + 8])
                    hash_bytes = bytes(self.shm.buf[offset + 8 : offset + 24])

                    # 读取结束时的版本号
                    v2 = int.from_bytes(self.shm.buf[4:8], byteorder='big')
                    if v1 == v2:
                        # 一致性校验通过！
                        rec_id = int.from_bytes(id_bytes, byteorder='big')
                        rec_hash = hash_bytes.hex()
                        records.append((rec_id, rec_hash))
                        break
                    else:
                        # 期间发生写入，自旋重试
                        time.sleep(0.0001)
                        retries += 1
                        if retries > 100:
                            break

            return records
        except Exception as e:
            print(f"[SharedMemory ERROR] Failed to pull records from shared memory: {e}")
            return []

    def close(self, unlink: bool = False):
        """解开本进程的共享内存句柄附着并可选择性销毁物理共享内存块"""
        if self.shm:
            try:
                self.shm.close()
            except Exception:
                pass
            if unlink:
                try:
                    self.shm.unlink()
                    print(f"[SharedMemory] Successfully unlinked and destroyed shared memory '{self.shm_name}'.")
                except Exception as e:
                    # 避免在已被其它进程删除时报错
                    pass
