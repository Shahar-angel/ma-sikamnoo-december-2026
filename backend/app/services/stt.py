"""Speech to text through OpenAI audio transcription. The audio and the transcript are never logged or stored: the caller logs sizes only.
Two models: the short fields use the cheap one, the opening and the visit notes (up to 120 s of free speech) use the stronger one."""
STT_DEFAULT = "gpt-4o-mini-transcribe"
STT_LONG_DEFAULT = "gpt-4o-transcribe"
PROMPT = ("תמלול בעברית של בעל מקצוע בשטח שמדבר עם לקוח או מכתיב פתיחת עבודה. מקצועות: אינסטלטור, חשמלאי, שרברב, גנן, מנעולן, טכנאי מזגנים, צבעי, נגר, רצף. "
          "מילים: ברז, ניאגרה, סיפון, דוד שמש, נזילה, סתימה, ביוב, לוח חשמל, שקע, מפסק, מזגן, אבחון, ביקור אבחון, הצעת מחיר, תוספת, חריגה, חלק, עבודה, מע\"מ, שקלים, ש\"ח. "
          "מספרים: מאה חמישים, מאתיים, אלף ארבע מאות, אפס חמש אפס, מספר טלפון עם ספרות. כתובות ושמות ישראליים: הרצל 10 תל אביב, רחוב הגפן 5 רעננה, שדרות ירושלים, "
          "דנה כהן, אלדד לוי, יוסי מזרחי, מירב אבוטבול. תאריכים: מחר בעשר, ביום שלישי בבוקר, ב-8 בדצמבר.")
PROMPT_EN = "An e-mail address spelled out in English, for example: john dot smith at gmail dot com, or shahar at outlook dot co dot il."  # the e-mail field: English only
ALLOWED = {"audio/wav": "wav", "audio/ogg": "ogg", "audio/webm": "webm", "audio/mp4": "m4a"}  # by content; mp3 is a valid file elsewhere, not a recording here
MAX_AUDIO = 4 * 1024 * 1024  # 120 s at up to ~250 kbps; the recorder sends about 6 KB per second
MIN_AUDIO = 600  # smaller than this holds no speech: answered with an empty text, no paid call
USER_DAILY = 60  # paid calls per user per day
GLOBAL_DAILY = 2000  # paid calls for everyone per day (a stolen account cannot empty the account)
CONCURRENT = 4  # transcriptions running at the same moment; more are refused with 503 stt_busy


class Stt:
    def __init__(self, api_key: str, model: str = STT_DEFAULT, client=None, long_model: str = STT_LONG_DEFAULT):
        if client is None:
            from openai import AsyncOpenAI
            client = AsyncOpenAI(api_key=api_key, timeout=60, max_retries=0)  # no retries: every attempt costs
        self._client, self._model, self._long = client, model, long_model

    async def transcribe(self, data: bytes, mime: str, long: bool = False, lang: str = "he") -> str:
        r = await self._client.audio.transcriptions.create(model=self._long if long else self._model, file=(f"rec.{ALLOWED[mime]}", data, mime), language=lang, prompt=PROMPT_EN if lang == "en" else PROMPT)
        return (getattr(r, "text", "") or "").strip()
