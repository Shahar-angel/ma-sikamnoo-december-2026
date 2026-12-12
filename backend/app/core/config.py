"""Settings from os.environ only. Secret fields are excluded from repr, so they never reach logs."""
import os
import re
from dataclasses import dataclass, field
from urllib.parse import urlparse


@dataclass(frozen=True)
class Settings:
    supabase_url: str
    publishable_key: str = field(repr=False)
    secret_key: str = field(default="", repr=False)  # only services/portal, permissions and audit use it
    portal_base_url: str = ""
    portal_token_days: int = 30
    portal_rate_limit_per_minute: int = 60
    allowed_origins: tuple[str, ...] = ()
    trust_proxy: bool = False
    rate_limit_per_minute: int = 120
    request_timeout: float = 10.0
    max_upload_bytes: int = 25 * 1024 * 1024  # same as the bucket's limit; tests lower it
    ai_engine: str = "mock"
    openai_model: str = "gpt-5-nano"  # OPENAI_MODEL: a model name, any
    openai_stt_model: str = "gpt-4o-mini-transcribe"  # OPENAI_STT_MODEL (short fields)
    openai_stt_model_long: str = "gpt-4o-transcribe"  # OPENAI_STT_MODEL_LONG (the opening and the visit notes)
    openai_api_key: str = field(default="", repr=False)  # AI_ENGINE=openai; blank = the rules answer
    messaging: str = "simulated"  # the only sender until a provider is chosen; anything else fails at startup
    ai_min_confidence: float = 0.5  # below it the task asks a question instead of guessing
    # Google Calendar: all four blank = the feature is off. TOKEN_ENCRYPTION_KEY: Fernet keys, comma separated, the first encrypts.
    google_client_id: str = ""
    google_client_secret: str = field(default="", repr=False)
    google_redirect_uri: str = ""
    token_encryption_key: str = field(default="", repr=False)

    @property
    def calendar_enabled(self) -> bool:
        return all((self.google_client_id, self.google_client_secret, self.google_redirect_uri, self.token_encryption_key))

    @property
    def auth_url(self) -> str:
        return f"{self.supabase_url}/auth/v1"

    @classmethod
    def from_env(cls) -> "Settings":
        env = os.environ

        def need(name: str) -> str:
            if not env.get(name):
                raise RuntimeError(f"missing required setting {name}")  # name only, never a value
            return env[name]

        def opt(name: str, default: str) -> str:
            return env.get(name, "").strip() or default  # a blank line copied from .env.example means "use the default"

        url = need("SUPABASE_URL").rstrip("/")
        u = urlparse(url)
        if u.scheme not in ("http", "https") or not u.hostname or (u.scheme == "http" and u.hostname not in ("localhost", "127.0.0.1")):
            raise RuntimeError("SUPABASE_URL must be https (http only for localhost)")
        origins = tuple(o.strip().rstrip("/") for o in env.get("ALLOWED_ORIGINS", "").split(",") if o.strip())
        if "*" in origins:
            raise RuntimeError("ALLOWED_ORIGINS must list explicit origins")
        base = env.get("PORTAL_BASE_URL", "").strip().rstrip("/")
        pu = urlparse(base)
        if base and (pu.scheme not in ("http", "https") or not pu.hostname or pu.fragment or pu.query
                     or (pu.scheme == "http" and pu.hostname not in ("localhost", "127.0.0.1"))):
            raise RuntimeError("PORTAL_BASE_URL must be https (http only for localhost)")
        openai_model = opt("OPENAI_MODEL", "gpt-5-nano")
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,63}", openai_model):
            raise RuntimeError("OPENAI_MODEL is not a valid model name")
        stt_model = opt("OPENAI_STT_MODEL", "gpt-4o-mini-transcribe")
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,63}", stt_model):
            raise RuntimeError("OPENAI_STT_MODEL is not a valid model name")
        stt_long = opt("OPENAI_STT_MODEL_LONG", "gpt-4o-transcribe")
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,63}", stt_long):
            raise RuntimeError("OPENAI_STT_MODEL_LONG is not a valid model name")
        days = int(opt("PORTAL_TOKEN_DAYS", "30"))
        if not 1 <= days <= 365:
            raise RuntimeError("PORTAL_TOKEN_DAYS must be 1..365")
        g = {n: env.get(n, "").strip() for n in ("GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET", "GOOGLE_REDIRECT_URI", "TOKEN_ENCRYPTION_KEY")}
        if any(g.values()):
            missing = [n for n, v in g.items() if not v]
            if missing:
                raise RuntimeError("Google Calendar settings are incomplete, missing " + ", ".join(missing))  # names only
            ru = urlparse(g["GOOGLE_REDIRECT_URI"])
            if (ru.scheme not in ("http", "https") or not ru.hostname or ru.fragment or ru.query or ru.username or ru.password
                    or (ru.scheme == "http" and ru.hostname not in ("localhost", "127.0.0.1"))):
                raise RuntimeError("GOOGLE_REDIRECT_URI must be https (http only for localhost), without query or fragment")
            from app.services.google_calendar import Vault  # validates the keys: a bad key stops the start, never a request
            try:
                Vault(g["TOKEN_ENCRYPTION_KEY"])
            except ValueError:
                raise RuntimeError("TOKEN_ENCRYPTION_KEY must be Fernet keys, comma separated")
        return cls(
            google_client_id=g["GOOGLE_CLIENT_ID"], google_client_secret=g["GOOGLE_CLIENT_SECRET"],
            google_redirect_uri=g["GOOGLE_REDIRECT_URI"], token_encryption_key=g["TOKEN_ENCRYPTION_KEY"],
            supabase_url=url,
            publishable_key=need("SUPABASE_PUBLISHABLE_KEY"),
            secret_key=env.get("SUPABASE_SECRET_KEY", ""),
            portal_base_url=base,
            portal_token_days=days,
            allowed_origins=origins,
            trust_proxy=env.get("TRUST_PROXY", "").lower() in ("1", "true", "yes"),
            rate_limit_per_minute=int(opt("RATE_LIMIT_PER_MINUTE", "120")),
            ai_engine=opt("AI_ENGINE", "mock").lower(),
            openai_api_key=env.get("OPENAI_API_KEY", "").strip(),
            openai_model=openai_model,
            openai_stt_model=stt_model,
            openai_stt_model_long=stt_long,
            messaging=opt("MESSAGING", "simulated").lower(),
        )
