"""FastAPI application factory."""

from typing import Literal

from fastapi import FastAPI
from pydantic import BaseModel


class Health(BaseModel):
    status: Literal["ok"]


def create_app() -> FastAPI:
    app = FastAPI(title="osint-poi")

    @app.get("/health")
    def health() -> Health:
        return Health(status="ok")

    return app
