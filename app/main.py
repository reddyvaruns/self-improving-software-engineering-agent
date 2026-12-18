from __future__ import annotations

import logging
import time
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy import select
from datetime import datetime, timedelta, timezone

from . import models  # noqa: F401 - registers all ORM tables on Base metadata
from .api.routes import router
from .cache import connect_redis, redis_health
from .config import settings
from .db import Base, SessionLocal, engine
from .memory.factory import build_memory_service
from .models import Role, WorkerHeartbeat


logging.basicConfig(
    level=logging.DEBUG if settings.debug else logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
log = logging.getLogger("engineering_agent")


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.db_ready = False
    app.state.redis_ready = False
    app.state.memory = None
    # Local fallback for first boot. Alembic is also provided for repeatable deployment.
    try:
        Base.metadata.create_all(engine)
        with SessionLocal() as db:
            db.execute(text("SELECT 1"))
            for name, description in (("admin", "System administrator and project owner"),
                                     ("engineer", "Project engineer"),
                                     ("reviewer", "Authorized code-change reviewer")):
                if db.get(Role, name) is None:
                    db.add(Role(name=name, description=description))
            db.commit()
        app.state.db_ready = True
    except Exception as exc:
        log.error("Database startup check failed (%s)", type(exc).__name__)
    app.state.redis = connect_redis()
    app.state.redis_ready = app.state.redis is not None
    if app.state.db_ready:
        try:
            # Recovery is serialized by the dedicated worker; API replicas only read memory.
            app.state.memory = build_memory_service(recover_pending=False)
        except Exception as exc:
            log.error("Persistent memory startup failed (%s)", type(exc).__name__)
    yield
    if app.state.redis is not None:
        try:
            app.state.redis.close()
        except Exception:
            log.exception("Redis shutdown failed")
    engine.dispose()


app = FastAPI(
    title=settings.app_name,
    version="0.1.0",
    description="Self-improving software engineering agent with human approval and isolated execution.",
    docs_url="/docs",
    redoc_url="/redoc",
    lifespan=lifespan,
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[f"http://localhost:{settings.frontend_port}", f"http://127.0.0.1:{settings.frontend_port}"],
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
    allow_headers=["Authorization", "Content-Type", "X-Request-ID"],
)


@app.middleware("http")
async def request_context(request: Request, call_next):
    request_id = request.headers.get("X-Request-ID", str(uuid.uuid4()))[:64]
    started = time.monotonic()
    try:
        response = await call_next(request)
    except Exception as exc:
        log.exception("Unhandled request exception", extra={"request_id": request_id, "path": request.url.path})
        response = JSONResponse(status_code=500, content={"error": "Internal server error", "request_id": request_id})
    response.headers["X-Request-ID"] = request_id
    log.info("request_complete", extra={"request_id": request_id, "path": request.url.path,
                                        "method": request.method, "status": response.status_code,
                                        "duration_ms": round((time.monotonic() - started) * 1000, 2)})
    return response


app.include_router(router, prefix="/api/v1")


@app.get("/health/live", tags=["health"])
def live():
    return {"status": "alive", "app": settings.app_name}


@app.get("/health/ready", tags=["health"])
def ready():
    db_ok = False
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        db_ok = True
    except Exception as exc:
        log.warning("Database readiness failed (%s)", type(exc).__name__)
    redis_ok = redis_health()
    memory_ok = bool(app.state.memory and app.state.memory.health()) if settings.memory_enabled else True
    worker = None
    try:
        with SessionLocal() as db:
            worker = db.scalar(select(WorkerHeartbeat).order_by(WorkerHeartbeat.last_seen.desc()).limit(1))
    except Exception as exc:
        log.warning("Worker readiness query failed (%s)", type(exc).__name__)
    worker_ok = bool(worker and worker.status == "ready" and
                     worker.last_seen >= datetime.now(timezone.utc) - timedelta(seconds=30))
    ready_state = db_ok and redis_ok and memory_ok and worker_ok
    return JSONResponse(status_code=200 if ready_state else 503, content={
        "status": "ready" if ready_state else "degraded",
        "checks": {"postgres": db_ok, "redis": redis_ok, "worker": worker_ok,
                   "docker_sandbox": bool(worker and worker.sandbox_ready),
                   "memory": memory_ok, "memory_detail": "Chroma/embedding configured" if memory_ok else "not ready"},
    })
