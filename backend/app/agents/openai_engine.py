"""OpenAI adapter of the opening extraction (the prompt, schema, validation and fallback are in extract.py). Another provider is another file like this one."""
import re

from app.agents.extract import LLMEngine, SCHEMA, Unavailable

OPENAI_DEFAULT = "gpt-5-nano"  # the cheapest model in the installed SDK's model list
MODEL_RE = r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,63}$"
REASONING = ("gpt-5", "o1", "o3", "o4")  # reasoning models take reasoning.effort; the lowest is used


class OpenAIEngine(LLMEngine):
    name = "openai"

    def __init__(self, api_key: str = "", client=None, model: str = OPENAI_DEFAULT):
        if not re.fullmatch(MODEL_RE, model or ""):
            raise RuntimeError("OPENAI_MODEL is not a valid model name")
        super().__init__(api_key, client, model)

    def _make(self, key):
        from openai import AsyncOpenAI
        return AsyncOpenAI(api_key=key, timeout=15, max_retries=1)

    async def _call(self, system: str, user: str, schema: dict = SCHEMA, name: str = "opening") -> str:
        kw = dict(model=self._model, max_output_tokens=1500, instructions=system, input=user,
                  text={"format": {"type": "json_schema", "name": name, "schema": schema, "strict": True}})
        if self._model.startswith(REASONING):
            kw["reasoning"] = {"effort": "minimal"}
        r = await self._client.responses.create(**kw)
        if r.status != "completed":  # incomplete (cut off at max_output_tokens), failed, cancelled
            raise Unavailable(str(r.status))
        if any(getattr(c, "type", "") == "refusal" for o in r.output for c in (getattr(o, "content", None) or [])):
            raise Unavailable("refusal")
        return r.output_text
