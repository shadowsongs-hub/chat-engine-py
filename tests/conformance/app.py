"""A FastAPI app that serves the contract routes with the scripted conformance runner."""

from fastapi import FastAPI

from chat_engine.fastapi import mount_chat_turns
from chat_engine.service.conformance import ConformanceBackend, ConformanceRunner


def create_app() -> FastAPI:
    """The app the chat-conformance suite drives. Scoped under ``/api/conf``."""
    app = FastAPI()
    mount_chat_turns(app, "/api/{scope}", ConformanceBackend(), ConformanceRunner())
    return app
