import logging
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from app.api.deps import current_user
from app.api.routes import applications, auth, cv, drafts, health, ingest, jobs, settings as settings_routes
from app.core.config import get_settings
from app.db.owner import system
from app.db.session import SessionLocal
from app.ingest import runner
from app.services import auth as auth_service, pipeline, settings_store
from app.services.pdf import STATIC_DIR

log = logging.getLogger("apta")

settings = get_settings()
logging.basicConfig(
    level=settings.log_level.upper(),
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)



@asynccontextmanager
async def lifespan(_: FastAPI):
    try:
        async with SessionLocal() as session:
            if n := await pipeline.recover_interrupted(system(session)):  # every user's jobs
                log.warning("marked %d interrupted tailoring job(s) as failed", n)
            if n := await runner.recover_interrupted(system(session), ["api"]):  # "Ingest now" runs
                log.warning("closed %d ingest run(s) interrupted by the restart", n)
    except Exception:
        log.exception("startup recovery skipped")
    await auth_service.ensure_admin(SessionLocal, settings)
    await settings_store.startup(SessionLocal, settings.admin_email)
    yield


DESCRIPTION = """
Human-in-the-loop job applications: paste jobs, tailor your master CV to each one
with an LLM, review and edit the draft, then approve it to get the resume PDF.

**Typical flow**
1. `POST /cv` once: your master CV (or run `scripts/seed_cv.py`).
2. `POST /jobs`: add a posting.
3. `POST /jobs/{job_id}/tailor`, then poll `GET /jobs/{job_id}` until it is `in_review` (or `failed`, with `error` set).
4. `GET /drafts/{draft_id}/preview`: open the URL in a browser tab to see the resume
   (Swagger shows it as raw HTML).
5. `PATCH /drafts/{draft_id}/content` with your edits (send the `content` from `GET /drafts/{draft_id}`).
6. `POST /drafts/{draft_id}/approve`: renders the PDF, locks the draft and marks the job `approved`.
7. `GET /drafts/{draft_id}/pdf` and `GET /drafts/{draft_id}/cover-letter`.
"""

TAGS = [
    {"name": "health", "description": "Is the API up and can it reach the database?"},
    {"name": "master-cv", "description": "Your master CV, stored as append-only versions. One version is active."},
    {"name": "jobs", "description": "The job queue: add postings, triage them and start tailoring."},
    {"name": "drafts", "description": "Tailored drafts: review, edit, approve, and download the resume PDF and cover letter."},
    {"name": "ingest", "description": "Automatic job ingestion: sources, runs, and fetching now."},
    {"name": "settings", "description": "What the Settings page edits. Saved values override .env; secrets stay in .env."},
    {"name": "auth", "description": "Sign in with Google, who is signed in, sign out."},
]

app = FastAPI(
    title="Apta API",
    version="0.1.0",
    description=DESCRIPTION,
    openapi_tags=TAGS,
    swagger_ui_parameters={"docExpansion": "list", "tryItOutEnabled": True, "displayRequestDuration": True},
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.exception_handler(RequestValidationError)
async def validation_error_handler(_: Request, exc: RequestValidationError) -> JSONResponse:
    # FastAPI's default echoes the whole request body back in `input`, which buries
    # the actual error when the body is a full CV. Keep only where and what.
    errors = [
        {"loc": ".".join(map(str, e["loc"])), "msg": e["msg"], "type": e["type"]}
        for e in exc.errors()
    ]
    return JSONResponse(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, content={"detail": errors})


@app.get("/", include_in_schema=False)
async def root() -> RedirectResponse:
    return RedirectResponse("/docs")


# Open: the health check and signing in. Everything else needs a session (401 otherwise).
app.include_router(health.router)
app.include_router(auth.router)
signed_in = [Depends(current_user)]
app.include_router(cv.router, dependencies=signed_in)
app.include_router(jobs.router, dependencies=signed_in)
app.include_router(drafts.router, dependencies=signed_in)
app.include_router(applications.router, dependencies=signed_in)
app.include_router(ingest.router, dependencies=signed_in)
app.include_router(settings_routes.router, dependencies=signed_in)
# Fonts the resume HTML loads, so the browser preview matches the PDF.
app.mount("/assets", StaticFiles(directory=STATIC_DIR), name="assets")
