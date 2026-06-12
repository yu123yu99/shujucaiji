#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import os
import sys
import io
import argparse

from src.config.config_manager import ConfigManager
from src.checker.hardware import HardwareMonitor
from src.checker.database import DatabaseDiagnoser
from src.checker.queue import QueueDiagnoser
from src.checker.healer import SystemAutoHealer
from src.checker.report import ReportGenerator

def configure_console_encoding() -> None:
    if sys.platform != "win32":
        return
    try:
        sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
        sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8")
    except Exception:
        pass


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="System Health & Self-Healing Inspector")
    parser.add_argument("--heal", action="store_true", default=False, help="一键物理自愈与超期资源回收开关")
    return parser


def main():
    """
    智能数据采集与立体标注平台 - 自动化性能体检与自愈巡检系统入口。
    驱动各模块化组件执行多核扫描、时延回显、活体探针以及一键强杀自愈。
    """
    configure_console_encoding()
    print("=" * 65)
    print("🛸 ANTIGRAVITY AI - SYSTEM HEALTH & SELF-HEALING INSPECTOR")
    print("=" * 65)

    # 实例化全局配置管理器，确保无硬编码
    config_mgr = ConfigManager()

    # 解析命令行参数
    parser = build_arg_parser()
    args = parser.parse_args()

    # 1. 硬件多核资源扫描
    print("生产环境诊断: [1/5] 扫描多核物理硬件状态中...")
    hw_monitor = HardwareMonitor(config_mgr)
    hw_results = hw_monitor.run_all()
    print(f"   -> CPU 负载: {hw_results['cpu']['usage_percent']}% ({hw_results['cpu']['cores']} 核)")
    print(f"   -> 内存占用: {hw_results['memory']['usage_percent']}% ({hw_results['memory']['used_mb']:.1f} / {hw_results['memory']['total_mb']:.1f} MB)")
    print(f"   -> 磁盘空间: {hw_results['disk']['usage_percent']}% ({hw_results['disk']['used_gb']:.1f} / {hw_results['disk']['total_gb']:.1f} GB)")
    print(f"   -> 总体评估: {hw_results['overall_status']}")
    print("-" * 50)

    # 2. 数据库事务微秒级延迟回显
    print("数据库事务探针: [2/5] 测试核心数据库事务延迟中...")
    db_diagnoser = DatabaseDiagnoser(config_mgr)
    db_results = db_diagnoser.measure_latency()
    print(f"   -> 数据库类型: {db_results['db_type'].upper()}")
    print(f"   -> 事务读取时延 (SELECT 1): {db_results['read_latency_ms']} ms ({db_results['read_status']})")
    print(f"   -> 事务写入时延 (MERGE 心跳): {db_results['write_latency_ms']} ms ({db_results['write_status']})")
    print("-" * 50)

    # 3. Redis/Celery 活体队列心跳探测
    print("活体集群探针: [3/5] 探测异步消息队列与 Celery 集群中...")
    queue_diagnoser = QueueDiagnoser(config_mgr)
    queue_results = queue_diagnoser.run_all()
    print(f"   -> Redis 缓存时延: {queue_results['redis']['latency_ms']} ms ({queue_results['redis']['status']})")
    print(f"   -> Celery Worker 数量: {queue_results['celery']['worker_count']} 在线节点")
    print(f"   -> Celery 积压任务数: {queue_results['redis']['queue_backlog']} 个任务")
    print("-" * 50)

    # 4. 执行一键物理自愈与超期资源回收
    healer_results = {
        "preview_cache": {"cleaned_count": 0, "failed_count": 0, "max_age_seconds": 900, "directory": "data/processed"},
        "zombie_locks": {"healed_count": 0, "lock_timeout_seconds": 900.0, "status": "SKIPPED"},
        "status": "SKIPPED"
    }
    if args.heal:
        print("物理自愈回收: [4/5] 开启一键物理自愈与超期协作僵尸锁强杀...")
        healer = SystemAutoHealer(config_mgr)
        healer_results = healer.run_all()
        print(f"   -> 物理回收超期算子预览图: 成功回收 {healer_results['preview_cache']['cleaned_count']} 个 proc_* 缓存")
        print(f"   -> 强杀多人协作僵尸独占锁: 成功释放 {healer_results['zombie_locks']['healed_count']} 个过期图片锁")
        print(f"   -> 自愈操作整体状态: {healer_results['status']}")
    else:
        print("物理自愈回收: [4/5] 一键物理自愈已跳过 (CommandLine --heal is False)")
    print("-" * 50)

    # 5. 生成精美科幻感 Markdown 体检报告
    print("极客巡检报告: [5/5] 物理装配并渲染科幻极客体检报告...")
    report_gen = ReportGenerator(config_mgr)
    report_file = report_gen.generate(hw_results, db_results, queue_results, healer_results)

    print("=" * 65)
    print("🏆 SYSTEM HEALTH DIAGNOSTICS & SELF-HEALING COMPLETED!")
    print(f"🚀 高保真巡检报告已导出至: {os.path.abspath(report_file)}")
    print("=" * 65)

if __name__ == "__main__":
    main()
