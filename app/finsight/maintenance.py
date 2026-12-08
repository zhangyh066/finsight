import json
import os
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

from app.schemas import utc_now


ROOT = Path(__file__).resolve().parent.parent.parent


@dataclass(frozen=True)
class MaintenanceStep:
    name: str
    script: str
    args: tuple[str, ...] = ()
    timeout_seconds: int = 600


CORE_STEPS = (
    MaintenanceStep(
        "analysis", "finsight_analyze.py",
        ("--all-pending", "--chunk-size", "20", "--max-batches", "50"),
        timeout_seconds=10800,
    ),
    MaintenanceStep("index", "finsight_build_index.py", timeout_seconds=1800),
    MaintenanceStep("topics", "finsight_build_topics.py"),
    MaintenanceStep("events", "finsight_detect_events.py"),
)
STEPS = (
    *CORE_STEPS[:2],
    MaintenanceStep("vector", "finsight_migrate_postgres.py"),
    *CORE_STEPS[2:],
    MaintenanceStep("business", "finsight_migrate_business_postgres.py"),
)


class MaintenanceError(RuntimeError):
    pass


def run_script(step: MaintenanceStep):
    environment = os.environ.copy()
    environment.update({
        "PYTHONPATH": str(ROOT),
        "PYTHONIOENCODING": "utf-8",
        "PYTHONDONTWRITEBYTECODE": "1",
    })
    try:
        completed = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / step.script), *step.args],
            cwd=ROOT,
            env=environment,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=step.timeout_seconds,
        )
    except subprocess.TimeoutExpired as exc:
        raise MaintenanceError(f"执行超过 {step.timeout_seconds} 秒，已停止后续步骤") from exc
    if completed.returncode != 0:
        detail = (completed.stderr or completed.stdout)[-2000:]
        raise MaintenanceError(f"进程退出码 {completed.returncode}：{detail}")
    try:
        return json.loads(completed.stdout)
    except json.JSONDecodeError as exc:
        raise MaintenanceError("脚本没有返回有效 JSON，不能按成功处理") from exc


def validate(step: MaintenanceStep, payload):
    if step.name == "analysis":
        stats = payload["analysis_stats"]
        if stats["unanalyzed_news_count"] or stats["partially_analyzed_news_count"]:
            raise MaintenanceError(
                f"仍有 {stats['unanalyzed_news_count']} 条未分析和 "
                f"{stats['partially_analyzed_news_count']} 条部分分析，停止后续索引步骤"
            )
        if any(run["status"] != "available" for run in payload["runs"]):
            raise MaintenanceError("分析批次包含非 available 状态，停止后续步骤")
    elif step.name == "index":
        if payload["status"]["status"] != "available" or not payload["status"]["current"]:
            raise MaintenanceError("新闻索引不是当前版本，停止向量迁移")
    elif step.name == "vector":
        if payload["status"] != "available" or not payload["verification"]["top1_matches"]:
            raise MaintenanceError("pgvector 迁移或最近邻校验失败")
    elif step.name == "topics":
        if payload["run"]["status"] != "available" or payload["run"]["errors"]:
            raise MaintenanceError("主题构建未完整成功，停止事件检测")
    elif step.name == "events":
        if payload["run"]["status"] not in {"available", "partial"} or payload["run"]["errors"]:
            raise MaintenanceError("事件候选检测失败，停止业务迁移")
    elif step.name == "business" and payload["status"] != "available":
        raise MaintenanceError("业务表逐行迁移核验失败")


def summary(step: MaintenanceStep, payload):
    if step.name == "analysis":
        stats = payload["analysis_stats"]
        return {
            "runs": payload["runs"],
            "news_total": stats["news_total"],
            "fully_analyzed_news_count": stats["fully_analyzed_news_count"],
            "unanalyzed_news_count": stats["unanalyzed_news_count"],
            "partially_analyzed_news_count": stats["partially_analyzed_news_count"],
            "task_success_count": stats["task_success_count"],
            "task_error_attempt_count": stats["task_error_attempt_count"],
        }
    if step.name == "index":
        return payload
    if step.name == "vector":
        return payload
    if step.name in {"topics", "events"}:
        return payload["run"]
    return {
        "table_count": payload["table_count"],
        "migrated_row_count": payload["migrated_row_count"],
        "skipped_tables": payload["skipped_tables"],
        "runtime_backend": payload["runtime_backend"],
        "runtime_postgres_tables": payload["runtime_postgres_tables"],
        "tables": payload["tables"],
    }


def run_maintenance(runner=run_script, steps=STEPS):
    started_at = utc_now()
    started = time.monotonic()
    records = []
    for step in steps:
        step_started = time.monotonic()
        try:
            payload = runner(step)
            validate(step, payload)
        except Exception as exc:
            records.append({
                "name": step.name,
                "script": step.script,
                "status": "error",
                "duration_ms": round((time.monotonic() - step_started) * 1000),
                "error": str(exc),
            })
            return {
                "status": "error",
                "completed": False,
                "started_at": started_at.isoformat(),
                "finished_at": utc_now().isoformat(),
                "duration_ms": round((time.monotonic() - started) * 1000),
                "step_count": len(records),
                "steps": records,
                "limitations": ["失败步骤之后的功能未执行；修复后需从头重跑，不能沿用本次成功状态。"],
            }
        records.append({
            "name": step.name,
            "script": step.script,
            "status": "partial" if step.name == "events" and payload["run"]["status"] == "partial" else "available",
            "duration_ms": round((time.monotonic() - step_started) * 1000),
            "summary": summary(step, payload),
        })
    return {
        "status": "partial" if any(record["status"] == "partial" for record in records) else "available",
        "completed": True,
        "started_at": started_at.isoformat(),
        "finished_at": utc_now().isoformat(),
        "duration_ms": round((time.monotonic() - started) * 1000),
        "step_count": len(records),
        "steps": records,
        "limitations": [
            "本命令是显式维护入口，不会自动接入 RSS 调度器。",
            "partial 只表示事件候选仍需人工核查或存在截断，不表示采集、索引或迁移失败。",
            "模型准确率、事件聚类指标和人工评审不会因维护完成而自动产生。",
        ],
    }


def main():
    report = run_maintenance()
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["completed"] else 1
