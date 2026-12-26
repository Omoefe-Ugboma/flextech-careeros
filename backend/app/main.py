import asyncio
import logging
from contextlib import asynccontextmanager

from anyio import to_thread
from fastapi import Depends, FastAPI
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.orm import Session
from fastapi.middleware.cors import CORSMiddleware

from app.core.body_limit import BodyLimitMiddleware
from app.core.config import settings
from app.core.database import get_db
from app.core.errors import register_exception_handlers
from app.core.logging_config import configure_logging
from app.core.request_context import REQUEST_ID_HEADER, RequestContextMiddleware
from app.core.security_headers import SecurityHeadersMiddleware
from app.core.unusable_text import refuse_unusable_text

# Configure logging before anything else logs.
configure_logging(settings.LOG_LEVEL, settings.LOG_FORMAT)

from app.api.candidates import router as candidates_router
from app.api.public_config import router as public_config_router
from app.api.job_descriptions import router as job_descriptions_router
from app.api.candidate_job_matches import (
    router as candidate_job_matches_router,
)
from app.api.account import router as account_router
from app.api.auth import router as auth_router
from app.api.candidate_access import router as candidate_access_router
from app.api.jobs import router as jobs_router
from app.api.admin import router as admin_router
from app.api.job_applications import router as job_applications_router
from app.api.workspace import router as workspace_router
from app.api.organization_members import router as organization_members_router
from app.api.organization_profile import router as organization_profile_router
from app.api.invitations import router as invitations_router
from app.api.registration_invitations import admin_router as registration_invitations_admin_router
from app.api.registration_invitations import public_router as registration_invitations_public_router
from app.api.second_factor import router as second_factor_router
from app.api.organization_insights import router as organization_insights_router
from app.api import employer_applications
from app.api.assistant import router as assistant_router
from app.api.career import router as career_router
from app.api.application_tracking import router as application_tracking_router
from app.api.interview_preparations import router as interview_preparations_router
from app.core import alerts
from app.core.ops_watch import OpsWatch
from app.services.email_outbox import run_outbox_pass
from app.services.account_deletion import run_purge_pass
from app.services.processing.cv_queue import QueueWorker
from app.services.processing.recovery import RecoveryWorker


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Crash recovery for abandoned processing claims runs in its own
    # thread (see app/services/processing/recovery.py). Startup does
    # not wait for it or need the database.
    worker = None
    outbox_worker = None
    alerts.monitor.start()

    if settings.PROCESSING_RECOVERY_ENABLED:
        worker = RecoveryWorker(interval_seconds=settings.PROCESSING_RECOVERY_INTERVAL_SECONDS)
        worker.start()
        # Undelivered organisation notices (services/email_outbox.py).
        outbox_worker = RecoveryWorker(
            interval_seconds=settings.PROCESSING_RECOVERY_INTERVAL_SECONDS,
            run_pass=run_outbox_pass,
            name="email-outbox",
        )
        outbox_worker.start()

    # CVs waiting to be read, and accounts due for erasure: each only when
    # switched on (core/config.py). The purge runs here, not on a separate
    # machine, because only this one can reach the CV files.
    extra_workers: list[RecoveryWorker] = []
    if settings.CV_QUEUE_ENABLED:
        extra_workers += [
            QueueWorker(interval_seconds=settings.PROCESSING_RECOVERY_INTERVAL_SECONDS, name=f"cv-queue-{n}")
            for n in range(1, settings.CV_QUEUE_WORKERS + 1)
        ]
    if settings.ACCOUNT_PURGE_ENABLED:
        extra_workers.append(
            RecoveryWorker(
                interval_seconds=settings.ACCOUNT_PURGE_INTERVAL_SECONDS,
                run_pass=run_purge_pass,
                name="account-purge",
            )
        )
    for each in extra_workers:
        each.start()

    watch = OpsWatch(
        limiter=to_thread.current_default_thread_limiter(),
        workers=[each for each in (worker, outbox_worker, *extra_workers) if each is not None],
    )
    watch.start()

    try:
        yield
    finally:
        alerts.monitor.stop()
        watch.stop()
        # All together, so their grace periods do not add up.
        await asyncio.gather(
            *(
                asyncio.to_thread(each.stop, settings.PROCESSING_RECOVERY_SHUTDOWN_GRACE_SECONDS)
                for each in extra_workers
            )
        )
        if outbox_worker is not None:
            await asyncio.to_thread(outbox_worker.stop, settings.PROCESSING_RECOVERY_SHUTDOWN_GRACE_SECONDS)
        if worker is not None:
            # Waits at most the grace period, off the event loop.
            await asyncio.to_thread(
                worker.stop,
                settings.PROCESSING_RECOVERY_SHUTDOWN_GRACE_SECONDS,
            )


# Create the FastAPI application first.
app = FastAPI(
    title="FlexTech CareerOS",
    description="AI-powered job application and career intelligence platform",
    version="1.0.0",
    lifespan=lifespan,
    dependencies=[Depends(refuse_unusable_text)],
    # The interactive docs and schema are for development only: a public
    # deployment does not publish its API map (or load the docs' CDN).
    docs_url=None if settings.APP_ENV == "production" else "/docs",
    redoc_url=None if settings.APP_ENV == "production" else "/redoc",
    openapi_url=None if settings.APP_ENV == "production" else "/openapi.json",
)


# Consistent JSON error responses for HTTP, validation, application
# and configuration errors.
register_exception_handlers(app)


# Middleware order: the last one added runs first (outermost).
#
# RequestContextMiddleware is added first so it sits *inside* CORS.
# That way even its last-resort 500 response passes back through the
# CORS middleware and the browser can read it, instead of reporting
# a misleading CORS failure.
app.add_middleware(BodyLimitMiddleware)  # innermost: its answers are logged like any other
app.add_middleware(RequestContextMiddleware)

# Allowed origins come from the CORS_ORIGINS setting.
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    # Let the frontend read the request ID from responses.
    expose_headers=[REQUEST_ID_HEADER],
)

# Outermost: every response, including CORS preflights and the last-
# resort 500, carries the security headers.
app.add_middleware(SecurityHeadersMiddleware, https=settings.COOKIE_SECURE)


# Register existing API routers.
app.include_router(candidates_router)
app.include_router(public_config_router)
app.include_router(job_descriptions_router)
app.include_router(candidate_job_matches_router)
app.include_router(auth_router)
app.include_router(account_router)
app.include_router(candidate_access_router)
app.include_router(jobs_router)
app.include_router(admin_router)
app.include_router(job_applications_router)
app.include_router(application_tracking_router)
app.include_router(interview_preparations_router)
app.include_router(career_router)
app.include_router(workspace_router)
app.include_router(organization_members_router)
app.include_router(organization_profile_router)
app.include_router(invitations_router)
app.include_router(registration_invitations_admin_router)
app.include_router(registration_invitations_public_router)
app.include_router(second_factor_router)
app.include_router(organization_insights_router)
app.include_router(assistant_router)
app.include_router(employer_applications.candidate_router)
app.include_router(employer_applications.organization_router)


@app.get("/")
def root():
    return {
        "message": "FlexTech CareerOS is running",
        "version": "1.0.0",
    }


logger = logging.getLogger(__name__)


@app.get("/health")
async def health_check():
    # async on purpose: it needs no worker thread, so a machine whose
    # threads are all busy is slow, not "dead" (Fly would restart it).
    return {"status": "healthy"}


@app.get("/health/ready")
def readiness_check(db: Session = Depends(get_db)):
    """Readiness: can this instance reach its database? ``/health`` stays
    a pure liveness check (Fly restarts a machine that fails it, which
    would not help when the database is down). Never reports why."""
    try:
        db.execute(text("SELECT 1"))
    except Exception as exc:
        if alerts.database_condition(exc) == "server_busy":
            logger.warning("Readiness check: database busy")
            alerts.monitor.failed("server_busy")
        else:
            logger.warning("Readiness check: database unreachable")
            alerts.monitor.raise_alert("database_unreachable")
        return JSONResponse(status_code=503, content={"status": "unavailable"})
    alerts.monitor.worked("database_unreachable")
    return {"status": "ready"}
