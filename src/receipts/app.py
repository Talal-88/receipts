from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Literal

from fastapi import FastAPI, Response
from pydantic import BaseModel

from receipts import __version__, orders
from receipts.config import Settings
from receipts.db import database_is_up, make_engine


class Health(BaseModel):
    status: Literal["ok", "degraded"]
    version: str
    database: Literal["up", "down"]


def create_app(settings: Settings | None = None) -> FastAPI:
    engine = make_engine(settings or Settings())

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        yield
        engine.dispose()

    app = FastAPI(title="Receipts", version=__version__, lifespan=lifespan)
    app.state.engine = engine
    app.include_router(orders.router)

    @app.get("/api/health", responses={503: {"model": Health}})
    def health(response: Response) -> Health:
        if database_is_up(engine):
            return Health(status="ok", version=__version__, database="up")
        response.status_code = 503
        return Health(status="degraded", version=__version__, database="down")

    return app
