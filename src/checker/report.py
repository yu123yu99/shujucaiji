import os
import datetime
from src.config.config_manager import ConfigManager

class ReportGenerator:
    """
    高保真、极客与科技质感 Markdown 体检巡检报告生成模块。
    负责收集诊断数据，生成带精美排版和自愈事件回显的专业报告，并安全存盘。
    """

    def __init__(self, config_manager: ConfigManager):
        self.config = config_manager

    def generate(self, hardware: dict, database: dict, queue: dict, healer: dict) -> str:
        """生成极具科幻色彩与排版美感的 Markdown 巡检文本"""
        now_str = datetime.datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S UTC")

        # 换算总体状态
        overall = "HEALTHY"
        status_emoji = "💚 [正常运行]"
        if "DANGER" in (hardware["overall_status"], database["overall_status"], queue["overall_status"]):
            overall = "DANGER"
            status_emoji = "🚨 [异常警报]"
        elif "WARNING" in (hardware["overall_status"], database["overall_status"], queue["overall_status"]):
            overall = "WARNING"
            status_emoji = "⚠️ [存在隐患]"

        md = f"""# 🛰️ ANTIGRAVITY 智能数据采集与立体标注平台
## 🛡️ 系统健康状况与物理自愈巡检报告

> **报告生成时间**: `{now_str}`
> **系统评估状态**: {status_emoji} (OVERALL: `{overall}`)

---

## 📈 1. 硬件多核资源监控 (Hardware Status)

| 核心组件 | 指标名称 | 实时数值 | 安全状态 |
| :--- | :--- | :--- | :--- |
| **CPU 处理器** | 核心总数 (Cores) | `{hardware["cpu"]["cores"]} Cores` | `{hardware["cpu"]["status"]}` |
| | 瞬时负载 (Usage) | `{hardware["cpu"]["usage_percent"]}%` | |
| **物理内存** | 总容量 (Total) | `{hardware["memory"]["total_mb"]} MB` | `{hardware["memory"]["status"]}` |
| | 已占用 (Used) | `{hardware["memory"]["used_mb"]} MB` | |
| | 使用率 (Percent) | `{hardware["memory"]["usage_percent"]}%` | |
| **磁盘空间** | 总容量 (Total) | `{hardware["disk"]["total_gb"]} GB` | `{hardware["disk"]["status"]}` |
| | 已占用 (Used) | `{hardware["disk"]["used_gb"]} GB` | |
| | 使用率 (Percent) | `{hardware["disk"]["usage_percent"]}%` | |

---

## 🗄️ 2. 核心数据仓与事务延迟 (Database Diagnostics)

* **配置数据库类型**: `{database["db_type"].upper()}`
* **极速事务读取时延 (SELECT 1)**: `{database["read_latency_ms"] if database["read_latency_ms"] is not None else "N/A"} ms` (`{database["read_status"]}`)
* **极速事务写入时延 (MERGE 心跳)**: `{database["write_latency_ms"] if database["write_latency_ms"] is not None else "N/A"} ms` (`{database["write_status"]}`)

---

## 🐳 3. 异步集群与心跳探针 (Queue & Celery Status)

### 3.1 Redis 缓存与代理
* **网络连接响应时延 (Ping)**: `{queue["redis"]["latency_ms"] if queue["redis"]["latency_ms"] is not None else "N/A"} ms` (`{queue["redis"]["status"]}`)
* **当前队列积压深度 (Celery Backlog)**: `{queue["redis"]["queue_backlog"]} 个待执行任务`
* **连通性明细**: `{queue["redis"]["details"]}`

### 3.2 Celery 分布式算子 Worker
* **活体在线节点数 (Online Workers)**: `{queue["celery"]["worker_count"]} 个节点`
* **瞬时运行中任务数 (Active Tasks)**: `{queue["celery"]["active_tasks"]} 个任务`
* **状态明细**: `{queue["celery"]["details"]}`

---

## ⚡ 4. 自动化物理自愈与超期回收记录 (Self-Healing Operations)

### 4.1 临时预览缓存回收
* **扫描物理路径**: `{healer["preview_cache"]["directory"]}`
* **回收超期预览图**: 成功回收并物理删除 **`{healer["preview_cache"]["cleaned_count"]} 个超期文件`**
* **超期判定门限 (preview_max_age_seconds)**: `{healer["preview_cache"]["max_age_seconds"]} 秒` (自适应读取自全局配置)

### 4.2 多人协作僵尸锁强杀
* **超期判定门限 (lock_timeout_seconds)**: `{healer["zombie_locks"]["lock_timeout_seconds"]} 秒` (自适应读取自全局配置)
* **强杀僵尸锁数量**: 成功强杀并物理释放 **`{healer["zombie_locks"]["healed_count"]} 个多人协作僵尸独占锁`**
* **自愈自愈状态**: `{healer["zombie_locks"]["status"]}`

---

> **Antigravity AI Engine Autonomic Self-Healing System**
> *系统处于高度自愈自治状态。无需人工干预。*
"""
        # 物理写盘
        base_dir = os.path.dirname(self.config.get("storage.logs_dir", "data/logs"))
        reports_dir = os.path.join(base_dir, "reports")
        os.makedirs(reports_dir, exist_ok=True)

        report_path = os.path.join(reports_dir, "health_check_report.md")
        with open(report_path, "w", encoding="utf-8") as f:
            f.write(md)

        return report_path
