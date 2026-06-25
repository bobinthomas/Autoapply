"""Background pipeline runner for the web UI."""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from applypilot.pipeline import STAGE_ORDER, run_pipeline
from applypilot import stage_progress


@dataclass
class PipelineRunState:
    running: bool = False
    stages: list[str] = field(default_factory=list)
    current_stage: str | None = None
    completed: list[dict[str, Any]] = field(default_factory=list)
    errors: dict[str, str] = field(default_factory=dict)
    started_at: str | None = None
    finished_at: str | None = None
    elapsed: float = 0.0
    error: str | None = None


_lock = threading.Lock()
_state = PipelineRunState()
_thread: threading.Thread | None = None


def get_state() -> dict[str, Any]:
    progress = stage_progress.get()
    with _lock:
        current = progress.get("stage") or _state.current_stage
        completed_stages = list(progress.get("completed") or [])
        if not completed_stages and _state.completed:
            completed_stages = [r["stage"] for r in _state.completed if r.get("stage")]
        planned = progress.get("planned") or list(_state.stages)
        return {
            "running": _state.running,
            "stages": list(_state.stages),
            "current_stage": current,
            "detail": progress.get("detail"),
            "completed_stages": completed_stages,
            "planned_stages": planned,
            "score_progress": progress.get("score_progress"),
            "completed": list(_state.completed),
            "errors": dict(_state.errors),
            "started_at": _state.started_at,
            "finished_at": _state.finished_at,
            "elapsed": _state.elapsed,
            "error": _state.error,
        }


def is_running() -> bool:
    with _lock:
        return _state.running


def _run(
    stages: list[str],
    min_score: int,
    workers: int,
    validation_mode: str,
    stream: bool,
    discover_override: dict | None = None,
) -> None:
    global _state
    started = time.time()
    with _lock:
        _state.running = True
        _state.stages = stages
        _state.current_stage = stages[0] if stages else None
        _state.completed = []
        _state.errors = {}
        _state.started_at = datetime.now(timezone.utc).isoformat()
        _state.finished_at = None
        _state.elapsed = 0.0
        _state.error = None
    stage_progress.clear()

    try:
        result = run_pipeline(
            stages=stages,
            min_score=min_score,
            workers=workers,
            validation_mode=validation_mode,
            stream=stream,
            dry_run=False,
            discover_override=discover_override,
        )
        with _lock:
            _state.completed = result.get("stages", [])
            _state.errors = result.get("errors", {})
            _state.elapsed = result.get("elapsed", time.time() - started)
    except Exception as e:
        with _lock:
            _state.error = str(e)
            _state.elapsed = time.time() - started
    finally:
        with _lock:
            _state.running = False
            _state.current_stage = None
            _state.finished_at = datetime.now(timezone.utc).isoformat()
        # Keep stage_progress until the next run so the UI stepper stays filled in.


def start(
    stages: list[str] | None = None,
    min_score: int = 7,
    workers: int = 1,
    validation_mode: str = "normal",
    stream: bool = False,
    discover_override: dict | None = None,
) -> bool:
    """Start pipeline in a background thread. Returns False if already running."""
    global _thread
    with _lock:
        if _state.running:
            return False
        stage_list = stages or ["all"]
        if "all" in stage_list:
            stage_list = list(STAGE_ORDER)

    _thread = threading.Thread(
        target=_run,
        args=(stage_list, min_score, workers, validation_mode, stream, discover_override),
        name="web-pipeline",
        daemon=True,
    )
    _thread.start()
    return True
