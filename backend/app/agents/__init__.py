"""The AI layer. It sees plain data and returns plain data: no database, no services, no network, no tools.
Everything it returns is validated by app/schemas/ai.py before it is stored, and only the professional's confirm acts on it."""
from typing import Protocol


class Engine(Protocol):
    name: str

    async def run(self, task: str, data: dict) -> dict:
        """-> {"engine", "confidence": 0..1, "question": str | None, "data": {...}} for the task's schema."""
        ...


def get_engine(name: str) -> Engine:
    if name == "mock":
        from app.agents.mock import MockEngine
        return MockEngine()
    raise RuntimeError("AI_ENGINE is not available until stage 6 (only 'mock')")  # startup error, the setting's name only
