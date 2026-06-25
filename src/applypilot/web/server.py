"""FastAPI application for the internal ApplyPilot web UI."""

from __future__ import annotations

import os
from pathlib import Path
from urllib.parse import quote, unquote

from fastapi import FastAPI, File, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, Field

from applypilot import __version__
from applypilot.config import (
    APP_DIR,
    ENV_PATH,
    PROFILE_PATH,
    RESUME_PATH,
    RESUME_PDF_PATH,
    SEARCH_CONFIG_PATH,
    get_tier,
    load_env,
    ensure_dirs,
)
from applypilot.database import get_connection, get_stats, init_db
from applypilot.pipeline import STAGE_ORDER
from applypilot.web import pipeline_runner
from applypilot.web import resume as resume_mod

WEB_DIR = Path(__file__).parent
templates = Jinja2Templates(directory=str(WEB_DIR / "templates"))


class PipelineRequest(BaseModel):
    stages: list[str] = Field(default_factory=lambda: ["all"])
    min_score: int = 7
    workers: int = 1
    validation: str = "normal"
    stream: bool = False
    skip_workday: bool = True
    skip_smartextract: bool = False


def create_app() -> FastAPI:
    app = FastAPI(
        title="ApplyPilot",
        description="Internal job search and application prep dashboard",
        version=__version__,
    )
    app.mount("/static", StaticFiles(directory=str(WEB_DIR / "static")), name="static")

    @app.on_event("startup")
    def _startup() -> None:
        load_env()
        ensure_dirs()
        init_db()

    @app.middleware("http")
    async def auth_middleware(request: Request, call_next):
        token = os.environ.get("APPLYPILOT_WEB_TOKEN")
        if token and request.url.path not in ("/health",):
            header = request.headers.get("Authorization", "")
            query = request.query_params.get("token", "")
            if header == f"Bearer {token}" or query == token:
                return await call_next(request)
            if request.url.path.startswith("/api/"):
                return JSONResponse({"detail": "Unauthorized"}, status_code=401)
            return HTMLResponse(
                "<h1>Unauthorized</h1><p>Set Authorization: Bearer &lt;token&gt; or ?token=</p>",
                status_code=401,
            )
        return await call_next(request)

    # ------------------------------------------------------------------
    # Pages
    # ------------------------------------------------------------------

    @app.get("/", response_class=HTMLResponse)
    async def index(request: Request):
        return templates.TemplateResponse(
            request,
            "index.html",
            {"version": __version__, "stages": list(STAGE_ORDER)},
        )

    @app.get("/jobs/{job_url:path}", response_class=HTMLResponse)
    async def job_page(request: Request, job_url: str):
        job = _fetch_job(unquote(job_url))
        if not job:
            raise HTTPException(404, "Job not found")
        return templates.TemplateResponse(
            request,
            "job.html",
            {"job": job, "version": __version__},
        )

    # ------------------------------------------------------------------
    # API
    # ------------------------------------------------------------------

    @app.get("/health")
    async def health():
        return {"status": "ok", "version": __version__}

    @app.get("/api/setup")
    async def setup_status():
        load_env()
        has_gemini = bool(os.environ.get("GEMINI_API_KEY"))
        has_openai = bool(os.environ.get("OPENAI_API_KEY"))
        has_local = bool(os.environ.get("LLM_URL"))
        llm_ok = has_gemini or has_openai or has_local

        return {
            "tier": get_tier(),
            "profile": PROFILE_PATH.exists(),
            "resume": RESUME_PATH.exists(),
            "resume_pdf": RESUME_PDF_PATH.exists(),
            "searches": SEARCH_CONFIG_PATH.exists(),
            "env": ENV_PATH.exists(),
            "llm_configured": llm_ok,
            "llm_provider": (
                "gemini" if has_gemini else "openai" if has_openai else "local" if has_local else None
            ),
            "app_dir": str(APP_DIR),
            **{k: v for k, v in resume_mod.get_resume_status().items() if k in ("ready_for_ai", "char_count")},
        }

    @app.get("/api/resume")
    async def resume_status():
        return resume_mod.get_resume_status()

    @app.post("/api/resume/upload")
    async def resume_upload(file: UploadFile = File(...)):
        if not file.filename:
            raise HTTPException(400, "No file selected")
        data = await file.read()
        try:
            result = resume_mod.save_resume(file.filename or "resume", data, file.content_type)
        except ValueError as e:
            raise HTTPException(400, str(e))
        return {"status": "ok", **result}

    @app.get("/api/resume/download")
    async def resume_download(kind: str = Query("txt", pattern="^(txt|pdf)$")):
        path = RESUME_PATH if kind == "txt" else RESUME_PDF_PATH
        if not path.is_file():
            raise HTTPException(404, f"resume.{kind} not found")
        media = "text/plain" if kind == "txt" else "application/pdf"
        return FileResponse(path, media_type=media, filename=path.name)

    @app.get("/api/stats")
    async def stats():
        return get_stats()

    @app.get("/api/pipeline/status")
    async def pipeline_status():
        return pipeline_runner.get_state()

    @app.post("/api/pipeline/run")
    async def pipeline_run(payload: PipelineRequest):
        if pipeline_runner.is_running():
            raise HTTPException(409, "Pipeline already running")

        valid = set(STAGE_ORDER) | {"all"}
        for s in payload.stages:
            if s not in valid:
                raise HTTPException(400, f"Unknown stage: {s}")

        if any(s in payload.stages for s in ("score", "tailor", "cover", "all")):
            from applypilot.config import check_tier
            try:
                check_tier(2, "AI scoring/tailoring")
            except SystemExit:
                raise HTTPException(
                    400,
                    "LLM API key required. Run applypilot init or set GEMINI_API_KEY in ~/.applypilot/.env",
                )

        started = pipeline_runner.start(
            stages=payload.stages,
            min_score=payload.min_score,
            workers=payload.workers,
            validation_mode=payload.validation,
            stream=payload.stream,
            discover_override={
                "skip_workday": payload.skip_workday,
                "skip_smartextract": payload.skip_smartextract,
            },
        )
        if not started:
            raise HTTPException(409, "Pipeline already running")
        return {"status": "started", "stages": payload.stages}

    @app.get("/api/jobs")
    async def list_jobs(
        min_score: int | None = Query(None, ge=1, le=10),
        site: str | None = None,
        q: str | None = None,
        ready_only: bool = False,
        limit: int = Query(100, ge=1, le=500),
        offset: int = Query(0, ge=0),
    ):
        conn = get_connection()
        conditions = ["1=1"]
        params: list = []

        if min_score is not None:
            conditions.append("fit_score >= ?")
            params.append(min_score)
        if site:
            conditions.append("site = ?")
            params.append(site)
        if q:
            conditions.append("(title LIKE ? OR location LIKE ? OR site LIKE ?)")
            like = f"%{q}%"
            params.extend([like, like, like])
        if ready_only:
            conditions.append("tailored_resume_path IS NOT NULL")

        where = " AND ".join(conditions)
        total = conn.execute(f"SELECT COUNT(*) FROM jobs WHERE {where}", params).fetchone()[0]
        rows = conn.execute(
            f"""
            SELECT url, title, salary, location, site, fit_score, score_reasoning,
                   tailored_resume_path, cover_letter_path, application_url,
                   full_description IS NOT NULL AS has_description
            FROM jobs WHERE {where}
            ORDER BY fit_score DESC NULLS LAST, discovered_at DESC
            LIMIT ? OFFSET ?
            """,
            [*params, limit, offset],
        ).fetchall()

        jobs = [dict(row) for row in rows]
        return {"total": total, "jobs": jobs, "limit": limit, "offset": offset}

    @app.get("/api/jobs/{job_url:path}")
    async def get_job(job_url: str):
        job = _fetch_job(unquote(job_url))
        if not job:
            raise HTTPException(404, "Job not found")
        return job

    @app.get("/api/jobs/{job_url:path}/resume")
    async def get_resume(job_url: str):
        job = _fetch_job(unquote(job_url))
        if not job or not job.get("tailored_resume_path"):
            raise HTTPException(404, "Tailored resume not found")
        path = Path(job["tailored_resume_path"])
        if not path.is_file():
            raise HTTPException(404, "Resume file missing on disk")
        return FileResponse(path, media_type="text/plain", filename=path.name)

    @app.get("/api/jobs/{job_url:path}/cover")
    async def get_cover(job_url: str):
        job = _fetch_job(unquote(job_url))
        if not job or not job.get("cover_letter_path"):
            raise HTTPException(404, "Cover letter not found")
        path = Path(job["cover_letter_path"])
        if not path.is_file():
            raise HTTPException(404, "Cover letter file missing on disk")
        return FileResponse(path, media_type="text/plain", filename=path.name)

    return app


def _fetch_job(url: str) -> dict | None:
    conn = get_connection()
    row = conn.execute("SELECT * FROM jobs WHERE url = ?", (url,)).fetchone()
    if not row:
        return None
    job = dict(row)
    job["job_path"] = quote(url, safe="")
    if job.get("tailored_resume_path"):
        p = Path(job["tailored_resume_path"])
        if p.is_file():
            job["tailored_resume_text"] = p.read_text(encoding="utf-8", errors="replace")
    if job.get("cover_letter_path"):
        p = Path(job["cover_letter_path"])
        if p.is_file():
            job["cover_letter_text"] = p.read_text(encoding="utf-8", errors="replace")
    return job


def run_server(host: str = "127.0.0.1", port: int = 8080, reload: bool = False) -> None:
    import uvicorn

    uvicorn.run(
        "applypilot.web.server:create_app",
        factory=True,
        host=host,
        port=port,
        reload=reload,
    )
