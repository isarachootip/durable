"""FastAPI application assembly for the Durable Execution Demo Dashboard."""
from contextlib import asynccontextmanager
import os
from pathlib import Path
from typing import AsyncIterator

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .api import router as api_router
from .process_manager import worker_manager
from .temporal_proxy import router as temporal_proxy_router

STATIC_DIR = Path(__file__).resolve().parent / "static"


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    if os.environ.get("AUTO_START_WORKER", "1") == "1":
        worker_manager.start(notify_bug=False)
    try:
        yield
    finally:
        worker_manager.kill()


app = FastAPI(title="Durable Execution Demo Dashboard", lifespan=lifespan)
app.include_router(api_router)
app.include_router(temporal_proxy_router)
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/")
async def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")
