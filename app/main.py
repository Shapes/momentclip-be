from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import settings
from app.services.auth import APIKeyMiddleware
from app.services.storage import ensure_dirs
from app.services.job_manager import job_manager
from app.routes.jobs import router as jobs_router
from app.routes.health import router as health_router


@asynccontextmanager
async def lifespan(app: FastAPI):
    ensure_dirs()
    job_manager.start()
    yield
    job_manager.shutdown()


app = FastAPI(
    title="MomentClip API",
    version="0.1.0",
    lifespan=lifespan,
)

app.add_middleware(APIKeyMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(jobs_router, prefix="/api")
app.include_router(health_router, prefix="/api")
