from fastapi import FastAPI
from pydantic import BaseModel

from receipts import __version__


class Health(BaseModel):
    status: str
    version: str


def create_app() -> FastAPI:
    app = FastAPI(title="Receipts", version=__version__)

    @app.get("/api/health")
    def health() -> Health:
        return Health(status="ok", version=__version__)

    return app
