"""The understanding model of the agent: one step = one Responses API call with strict function tools. No database here, and the model
never runs anything: it asks for a tool, the server answers. Another provider is another class with the same step()."""
from app.agents.openai_engine import REASONING


class AgentModel:
    def __init__(self, api_key: str, model: str, client=None, effort: str | None = None):
        """`effort`: reasoning effort; None keeps the lowest one the model's family accepts."""
        if client is None:
            from openai import AsyncOpenAI
            client = AsyncOpenAI(api_key=api_key, timeout=12, max_retries=1)
        self._client, self._model, self._effort = client, model, effort

    async def step(self, instructions: str, items: list[dict], tools: list[dict]) -> tuple[list[dict], int, int]:
        """-> (output items: {"type": "function_call", "call_id", "name", "arguments"} or {"type": "message", "text"}, input tokens, output tokens)."""
        kw = dict(model=self._model, instructions=instructions, input=items, tools=tools, parallel_tool_calls=True, max_output_tokens=1500, store=False)
        effort = self._effort or next((e for p, e in REASONING.items() if self._model.startswith(p)), None)
        if effort:
            kw["reasoning"] = {"effort": effort}
        r = await self._client.responses.create(**kw)
        if r.status != "completed":
            raise RuntimeError(f"model {r.status}")
        out = []
        for o in r.output:
            if o.type == "function_call":
                out.append({"type": "function_call", "call_id": o.call_id, "name": o.name, "arguments": o.arguments})
            elif o.type == "message":
                out.append({"type": "message", "text": "".join(getattr(c, "text", "") for c in o.content)})
        u = r.usage
        return out, getattr(u, "input_tokens", 0), getattr(u, "output_tokens", 0)
