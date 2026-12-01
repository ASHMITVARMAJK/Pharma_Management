import logging
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

import app.models  # noqa: F401  (register tables)
from app import emailer
from app.api.admin_routes import router as admin_router
from app.api.approvals_routes import router as approvals_router
from app.api.distribution_routes import router as distribution_router
from app.api.dashboard_routes import router as dashboard_router
from app.api.documents_routes import router as documents_router
from app.api.inventory_routes import router as inventory_router
from app.api.labels_routes import router as labels_router
from app.api.people_routes import router as people_router
from app.api.planning_routes import router as planning_router
from app.api.production_routes import router as production_router
from app.api.recall_routes import router as recall_router
from app.api.quality_routes import router as quality_router
from app.api.reports_routes import router as reports_router
from app.api.signature_routes import router as signature_router
from app.api.routes import router
from app.api.supplier_routes import router as supplier_router
from app.api.system_routes import router as system_router
from app.api.trace_routes import router as trace_router
from app.core import guard
from app.core.config import settings
from app.db.session import Base, engine

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("pharma")

PROD = settings.ENVIRONMENT == "production"
if PROD and (settings.SECRET_KEY.startswith(("dev-secret", "change-me")) or len(settings.SECRET_KEY) < 32):
    raise RuntimeError("Refusing to start in production with a weak/default SECRET_KEY (use 32+ random characters)")

# Dev convenience. In production set AUTO_CREATE_TABLES=false and run `alembic upgrade head`.
if settings.AUTO_CREATE_TABLES:
    Base.metadata.create_all(engine)

@asynccontextmanager
async def lifespan(_app: FastAPI):
    emailer.start_scheduler()  # no-op unless EMAIL_ENABLED and SMTP are configured
    yield
    emailer.stop_scheduler()


app = FastAPI(title="Integrated Pharmaceutical Industry Management System", lifespan=lifespan,
              docs_url=None if PROD else "/docs", redoc_url=None, openapi_url=None if PROD else "/openapi.json")
app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in settings.CORS_ORIGINS.split(",")],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def guard_and_log(request: Request, call_next):
    if request.method != "OPTIONS" and guard.rate_limited(request):
        resp = JSONResponse({"detail": "Too many requests. Slow down and try again shortly."}, status_code=429, headers={"Retry-After": "60"})
    else:
        start = time.perf_counter()
        resp = await call_next(request)
        log.info("%s %s -> %s (%.0f ms)", request.method, request.url.path, resp.status_code, (time.perf_counter() - start) * 1000)
    guard.apply_headers(request, resp)
    return resp


@app.exception_handler(Exception)
async def unhandled(request: Request, exc: Exception):
    log.exception("Unhandled error on %s %s", request.method, request.url.path)
    return JSONResponse({"detail": "Internal server error"}, status_code=500)


for r in (router, inventory_router, quality_router, production_router, distribution_router, trace_router,
          documents_router, reports_router, system_router, admin_router, planning_router, supplier_router,
          people_router, dashboard_router, labels_router, approvals_router, signature_router, recall_router):
    app.include_router(r)


@app.get("/api/health")
def health():
    return {"status": "ok"}
