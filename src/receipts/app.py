from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Literal

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from receipts import __version__
from receipts.api import docs, orders, tasks
from receipts.api.protection import keep_other_websites_out
from receipts.approvals import CannotAnswer
from receipts.config import Settings
from receipts.db import database_is_up, make_engine
from receipts.tasks import TaskRunning
from receipts.undo import CannotUndo


class Health(BaseModel):
    status: Literal["ok", "degraded"]
    version: str
    database: Literal["up", "down"]


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()
    worker = make_engine(settings.database_url)
    verifier = make_engine(settings.verifier_database_url)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        yield
        worker.dispose()
        verifier.dispose()

    app = FastAPI(
        title="Receipts", version=__version__, lifespan=lifespan, docs_url=None, redoc_url=None
    )
    app.state.worker, app.state.verifier = worker, verifier
    keep_other_websites_out(app)
    for part in (docs, orders, tasks):
        app.include_router(part.router)
    for reason in (CannotAnswer, CannotUndo, TaskRunning):
        app.add_exception_handler(reason, not_possible)

    @app.get("/api/health", responses={503: {"model": Health}})
    def health(response: Response) -> Health:
        if database_is_up(worker):
            return Health(status="ok", version=__version__, database="up")
        response.status_code = 503
        return Health(status="degraded", version=__version__, database="down")

    return app


def not_possible(_: Request, error: Exception) -> JSONResponse:
    """The request makes sense, but not for this task or not now. The error says why."""
    return JSONResponse({"detail": str(error)}, status_code=409)
