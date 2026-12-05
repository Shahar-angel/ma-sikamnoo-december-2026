"""The AI layer. It sees plain data and returns plain data: no database, no services, no network, no tools.
Everything it returns is validated by app/schemas/ai.py before it is stored, and only the professional's confirm acts on it."""
from typing import Protocol


class Engine(Protocol):
    name: str

    async def run(self, task: str, data: dict) -> dict:
        """-> {"engine", "confidence": 0..1, "question": str | None, "data": {...}} for the task's schema."""
        ...


def get_engine(name: str, api_key: str = "", model: str = "") -> Engine:
    if name == "mock":
        from app.agents.mock import MockEngine
        return MockEngine()
    if name == "openai":  # the opening proposal only; every other task stays on the mock. No key: the rules answer
        from app.agents.openai_engine import OpenAIEngine
        return OpenAIEngine(api_key, **({"model": model} if model else {}))
    raise RuntimeError("AI_ENGINE is not available (only 'mock' or 'openai')")  # startup error, the setting's name only
