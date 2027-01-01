from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Literal

from fastapi import FastAPI, Response
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from pydantic import BaseModel

from receipts import __version__
from receipts.api import orders, tasks
from receipts.config import Settings
from receipts.db import database_is_up, make_engine

# The API has no login, so it answers only requests addressed to this computer. Without this,
# a web page could point its own domain at 127.0.0.1 and read the data (DNS rebinding).
LOCAL_HOSTS = ["127.0.0.1", "localhost", "[::1]"]


class Health(BaseModel):
    status: Literal["ok", "degraded"]
    version: str
    database: Literal["up", "down"]


def create_app(settings: Settings | None = None) -> FastAPI:
    engine = make_engine((settings or Settings()).database_url)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        yield
        engine.dispose()

    app = FastAPI(title="Receipts", version=__version__, lifespan=lifespan)
    app.state.engine = engine
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=LOCAL_HOSTS, www_redirect=False)
    app.include_router(orders.router)
    app.include_router(tasks.router)

    @app.get("/api/health", responses={503: {"model": Health}})
    def health(response: Response) -> Health:
        if database_is_up(engine):
            return Health(status="ok", version=__version__, database="up")
        response.status_code = 503
        return Health(status="degraded", version=__version__, database="down")

    return app
