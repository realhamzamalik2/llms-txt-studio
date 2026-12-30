"""Local web app. It listens on 127.0.0.1 only."""

from __future__ import annotations

import json
import os
import queue
import threading
from collections.abc import Callable, Iterator
from dataclasses import asdict
from pathlib import Path

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .. import SPEC_VERSION, __version__
from ..compare import compare
from ..describe import LLMError, get_llm
from ..fetch import Fetcher, SnapshotFetcher
from ..fix import fix_text
from ..generate import generate
from ..notes import add_notes
from ..report import markdown_report
from ..validate import validate_site, validate_text

HERE = Path(__file__).parent


class ValidateJob(BaseModel):
    target: str = ""
    text: str = ""
    links: int = Field(20, ge=0, le=100)
    llm: str = "none"


class GenerateJob(BaseModel):
    site: str
    max_pages: int = Field(50, ge=1, le=500)
    llm: str = "none"
    absolute: bool = False


class CompareJob(BaseModel):
    sites: list[str] = Field(max_length=12)
    links: int = Field(10, ge=0, le=50)


class TextJob(BaseModel):
    text: str = Field(max_length=5_000_000)
    site: str = ""
    llm: str = "none"


def _stream(work: Callable) -> StreamingResponse:
    """Run work(progress) in a thread and send one JSON object per line."""
    events: queue.Queue = queue.Queue()

    def run() -> None:
        try:
            events.put({"result": work(lambda message: events.put({"progress": message}))})
        except (ValueError, LLMError) as exc:
            events.put({"error": str(exc)})
        except Exception as exc:  # the page must always get an answer
            events.put({"error": f"Something went wrong: {type(exc).__name__}: {exc}"})
        events.put(None)

    def lines() -> Iterator[str]:
        threading.Thread(target=run, daemon=True).start()
        while (event := events.get()) is not None:
            yield json.dumps(event, ensure_ascii=False) + "\n"

    return StreamingResponse(lines(), media_type="application/x-ndjson")


def create_app(
    snapshots: list[str] | None = None, delay: float = 0.5, max_requests: int = 300
) -> FastAPI:
    app = FastAPI(title="llms.txt Studio", docs_url=None, redoc_url=None)
    app.add_middleware(
        TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", "testserver"]
    )
    app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")
    pages = Jinja2Templates(directory=HERE / "templates")

    def fetcher() -> Fetcher:
        if snapshots:
            return SnapshotFetcher(*snapshots)
        return Fetcher(delay=delay, max_requests=max_requests)

    def full(report) -> dict:
        return report.as_dict() | {"markdown": markdown_report(report)}

    @app.get("/", response_class=HTMLResponse)
    def home(request: Request):
        context = {
            "version": __version__,
            "spec": SPEC_VERSION,
            "recorded": fetcher().recorded_at if snapshots else "",
            "gemini": bool(os.getenv("GEMINI_API_KEY")),
        }
        return pages.TemplateResponse(request, "index.html", context)

    @app.post("/api/validate")
    def api_validate(job: ValidateJob):
        def work(say):
            options = {"link_limit": job.links, "llm": get_llm(job.llm), "progress": say}
            if job.text.strip():
                return full(validate_text(job.text, job.target, fetcher(), **options))
            return full(validate_site(job.target, fetcher(), **options))

        return _stream(work)

    @app.post("/api/generate")
    def api_generate(job: GenerateJob):
        return _stream(
            lambda say: asdict(
                generate(
                    job.site,
                    fetcher(),
                    max_pages=job.max_pages,
                    llm=get_llm(job.llm),
                    relative=not job.absolute,
                    full=True,
                    progress=say,
                )
            )
        )

    @app.post("/api/compare")
    def api_compare(job: CompareJob):
        sites = [s for s in job.sites if s.strip()]
        return _stream(
            lambda say: [
                full(r) for r in compare(sites, fetcher(), progress=say, link_limit=job.links)
            ]
        )

    @app.post("/api/notes")
    def api_notes(job: TextJob):
        return _stream(
            lambda say: asdict(
                add_notes(job.text, job.site, fetcher(), get_llm(job.llm), progress=say)
            )
        )

    @app.post("/api/fix")
    def api_fix(job: TextJob):
        return asdict(fix_text(job.text, job.site))

    @app.post("/api/check")
    def api_check(job: TextJob):
        """Fast check while typing. No network."""
        return validate_text(job.text, job.site).as_dict()

    return app


def serve(port: int, snapshots: list[str] | None, delay: float, max_requests: int) -> None:
    print(f"llms.txt Studio is running at http://127.0.0.1:{port}  (Ctrl+C to stop)")
    uvicorn.run(
        create_app(snapshots, delay, max_requests),
        host="127.0.0.1",
        port=port,
        log_level="warning",
    )
