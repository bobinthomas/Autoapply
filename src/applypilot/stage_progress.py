"""Thread-safe stage detail for long-running pipeline steps (CLI + web UI)."""

from __future__ import annotations

import threading

_lock = threading.Lock()
_stage: str | None = None
_detail: str = ""
_completed: list[str] = []
_total_stages: list[str] = []
_score_progress: dict[str, int] = {}


def set_stage(stage: str | None) -> None:
    with _lock:
        global _stage
        _stage = stage


def set_detail(detail: str) -> None:
    with _lock:
        global _detail
        _detail = detail


def set_planned_stages(stages: list[str]) -> None:
    with _lock:
        global _total_stages, _completed
        _total_stages = list(stages)
        _completed = []


def mark_complete(stage: str) -> None:
    with _lock:
        if stage not in _completed:
            _completed.append(stage)


def set_score_progress(done: int, total: int) -> None:
    with _lock:
        global _score_progress
        _score_progress = {"done": done, "total": total}


def get() -> dict:
    with _lock:
        return {
            "stage": _stage,
            "detail": _detail or None,
            "completed": list(_completed),
            "planned": list(_total_stages),
            "score_progress": dict(_score_progress) if _score_progress else None,
        }


def clear() -> None:
    with _lock:
        global _stage, _detail, _completed, _total_stages, _score_progress
        _stage = None
        _detail = ""
        _completed = []
        _total_stages = []
        _score_progress = {}
