"""Speech to text through OpenAI audio transcription. The audio and the transcript are never logged or stored: the caller logs sizes only."""
STT_DEFAULT = "gpt-4o-mini-transcribe"
PROMPT = "תמלול בעברית של בעל מקצוע בשטח: ברז, דוד שמש, אינסטלציה, חשמלאי, מע\"מ, שקלים, כתובת, מספר טלפון, מאה חמישים, אבחון, הצעת מחיר."
ALLOWED = {"audio/wav": "wav", "audio/ogg": "ogg", "audio/webm": "webm", "audio/mp4": "m4a"}  # by content; mp3 is a valid file elsewhere, not a recording here
MAX_AUDIO = 2 * 1024 * 1024
MIN_AUDIO = 600  # smaller than this holds no speech: answered with an empty text, no paid call


class Stt:
    def __init__(self, api_key: str, model: str = STT_DEFAULT, client=None):
        if client is None:
            from openai import AsyncOpenAI
            client = AsyncOpenAI(api_key=api_key, timeout=30, max_retries=0)  # no retries: every attempt costs
        self._client, self._model = client, model

    async def transcribe(self, data: bytes, mime: str) -> str:
        r = await self._client.audio.transcriptions.create(model=self._model, file=(f"rec.{ALLOWED[mime]}", data, mime), language="he", prompt=PROMPT)
        return (getattr(r, "text", "") or "").strip()
