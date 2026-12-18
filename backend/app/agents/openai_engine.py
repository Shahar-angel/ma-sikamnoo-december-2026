"""OpenAI adapter of the opening extraction (the prompt, schema, validation and fallback are in extract.py). Another provider is another file like this one."""
import re

from app.agents.extract import LLMEngine, SCHEMA, Unavailable

OPENAI_DEFAULT = "gpt-6.1-terra"  # 17.12.2026: gpt-5-mini is deprecated (shutdown 11.12.2026), OpenAI names gpt-6.1-terra as its replacement; override with OPENAI_MODEL
MODEL_RE = r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,63}$"
REASONING = {"gpt-5": "minimal", "o1": "minimal", "o3": "minimal", "o4": "minimal", "gpt-6": "none"}  # reasoning models take reasoning.effort; the lowest one each family accepts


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
        effort = next((e for p, e in REASONING.items() if self._model.startswith(p)), None)
        if effort:
            kw["reasoning"] = {"effort": effort}
        r = await self._client.responses.create(**kw)
        if r.status != "completed":  # incomplete (cut off at max_output_tokens), failed, cancelled
            raise Unavailable(str(r.status))
        if any(getattr(c, "type", "") == "refusal" for o in r.output for c in (getattr(o, "content", None) or [])):
            raise Unavailable("refusal")
        return r.output_text
