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
    openai_model: str = "gpt-6.1-terra"  # OPENAI_MODEL: a model name, any
    openai_stt_model: str = "gpt-4o-mini-transcribe"  # OPENAI_STT_MODEL (short fields)
    openai_stt_model_long: str = "gpt-4o-transcribe"  # OPENAI_STT_MODEL_LONG (the opening and the visit notes)
    openai_api_key: str = field(default="", repr=False)  # AI_ENGINE=openai; blank = the rules answer
    # Live voice conversation (services/live.py). Off unless LIVE_VOICE=on; it uses OPENAI_API_KEY.
    live_voice: bool = False
    openai_live_model: str = "gpt-live-1.2"  # OPENAI_LIVE_MODEL
    live_voice_name: str = "meridian"  # LIVE_VOICE_NAME: there is no Hebrew voice, try others
    live_max_seconds: int = 600  # LIVE_MAX_SECONDS per conversation (the screen warns before the end)
    live_user_daily: int = 20  # LIVE_USER_DAILY: conversations per user per day
    live_global_daily: int = 100  # LIVE_GLOBAL_DAILY: conversations per day, everyone together
    live_user_monthly_minutes: int = 300  # LIVE_USER_MONTHLY_MINUTES: voice minutes per professional per calendar month, measured here
    agent_user_daily: int = 400  # AGENT_USER_DAILY: turns a professional may have understood per day (each is up to 4 model calls)
    agent_global_daily: int = 2000  # AGENT_GLOBAL_DAILY: turns per day, everyone together
    messaging: str = "simulated"  # "live": TextMe and Resend (services/providers.py checks the rest, at startup); anything else fails at startup
    textme_username: str = ""  # the three TEXTME_ settings: all blank = no SMS
    textme_token: str = field(default="", repr=False)
    textme_source: str = ""
    resend_api_key: str = field(default="", repr=False)  # with EMAIL_FROM; both blank = no e-mail
    email_from: str = ""
    messaging_allowlist: str = field(default="", repr=False)  # while MESSAGING_OPEN is not "true", live sending goes only to these
    messaging_open: bool = False
    message_hash_key: str = field(default="", repr=False)  # MESSAGE_HASH_KEY, 32+ characters, reminders job only, never rotated: it keys the opt-out list
    messaging_owner_cap: int = 60  # MESSAGING_OWNER_DAILY_CAP: live messages per professional per day
    messaging_global_cap: int = 300  # MESSAGING_GLOBAL_DAILY_CAP: live messages per day, everyone together
    customer_email: bool = False  # CUSTOMER_EMAIL=on: the screens ask for and take a customer's address. Turned on together with MESSAGING=live on the reminders job
    ai_min_confidence: float = 0.5  # below it the task asks a question instead of guessing
    # Google Calendar: all four blank = the feature is off. TOKEN_ENCRYPTION_KEY: Fernet keys, comma separated, the first encrypts.
    google_client_id: str = ""
    google_client_secret: str = field(default="", repr=False)
    google_redirect_uri: str = ""
    token_encryption_key: str = field(default="", repr=False)
    # Public site details (served in /config.js, set per environment, never in the repo). ENV=production makes the blanks a startup error (serve.py).
    env: str = "dev"
    a11y_name: str = ""  # the operator's accessibility coordinator
    a11y_email: str = ""
    a11y_phone: str = ""
    a11y_audit_date: str = ""
    a11y_updated_date: str = ""
    a11y_response_days: int = 14
    operator_name: str = ""
    operator_email: str = ""
    vapid_public_key: str = ""  # VAPID_PUBLIC_KEY / VAPID_PRIVATE_KEY / VAPID_SUBJECT: all blank = Web Push is off
    vapid_private_key: str = field(default="", repr=False)
    vapid_subject: str = ""
    retention_files_days: int = 0  # RETENTION_FILES_DAYS: 0 = the storage purge job does nothing (until the owner decides the period)

    @property
    def site(self) -> dict:
        return {"a11y": {"name": self.a11y_name, "email": self.a11y_email, "phone": self.a11y_phone, "auditDate": self.a11y_audit_date,
                         "updatedDate": self.a11y_updated_date, "responseDays": self.a11y_response_days},
                "operator": {"name": self.operator_name, "email": self.operator_email}}

    def production_gaps(self) -> list[str]:
        """Names of the site details still blank. Only ENV=production asks for them (the placeholders stay until the commercial launch)."""
        if self.env != "production":
            return []
        need = {"A11Y_COORDINATOR_NAME": self.a11y_name, "A11Y_COORDINATOR_EMAIL": self.a11y_email, "A11Y_COORDINATOR_PHONE": self.a11y_phone,
                "A11Y_AUDIT_DATE": self.a11y_audit_date, "A11Y_UPDATED_DATE": self.a11y_updated_date, "OPERATOR_NAME": self.operator_name, "OPERATOR_EMAIL": self.operator_email}
        return [k for k, v in need.items() if not v]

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
        openai_model = opt("OPENAI_MODEL", "gpt-6.1-terra")
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,63}", openai_model):
            raise RuntimeError("OPENAI_MODEL is not a valid model name")
        stt_model = opt("OPENAI_STT_MODEL", "gpt-4o-mini-transcribe")
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,63}", stt_model):
            raise RuntimeError("OPENAI_STT_MODEL is not a valid model name")
        stt_long = opt("OPENAI_STT_MODEL_LONG", "gpt-4o-transcribe")
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,63}", stt_long):
            raise RuntimeError("OPENAI_STT_MODEL_LONG is not a valid model name")
        live_on = env.get("LIVE_VOICE", "").strip().lower() == "on"
        live_model, live_name = opt("OPENAI_LIVE_MODEL", "gpt-live-1.2"), opt("LIVE_VOICE_NAME", "meridian")
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,63}", live_model):
            raise RuntimeError("OPENAI_LIVE_MODEL is not a valid model name")
        if not re.fullmatch(r"[a-z][a-z0-9_-]{0,63}", live_name):
            raise RuntimeError("LIVE_VOICE_NAME is not a valid voice name")
        if live_on and not env.get("OPENAI_API_KEY", "").strip():
            raise RuntimeError("LIVE_VOICE=on needs OPENAI_API_KEY")  # names only
        live = {}
        for name, default, low, high in (("LIVE_MAX_SECONDS", 600, 30, 600), ("LIVE_USER_DAILY", 20, 1, 1000), ("LIVE_GLOBAL_DAILY", 100, 1, 10000), ("LIVE_USER_MONTHLY_MINUTES", 300, 1, 10000), ("AGENT_USER_DAILY", 400, 1, 10000), ("AGENT_GLOBAL_DAILY", 2000, 1, 100000)):
            value = opt(name, str(default))
            if not re.fullmatch(r"[0-9]{1,5}", value) or not low <= int(value) <= high:
                raise RuntimeError(f"{name} must be {low}..{high}")
            live[name.lower()] = int(value)
        days = int(opt("PORTAL_TOKEN_DAYS", "30"))
        if not 1 <= days <= 365:
            raise RuntimeError("PORTAL_TOKEN_DAYS must be 1..365")
        caps = {}
        for name, default in (("MESSAGING_OWNER_DAILY_CAP", 60), ("MESSAGING_GLOBAL_DAILY_CAP", 300)):
            value = opt(name, str(default))
            if not re.fullmatch(r"[1-9][0-9]{0,5}", value):
                raise RuntimeError(f"{name} must be a positive number")
            caps[name] = int(value)
        customer_email = env.get("CUSTOMER_EMAIL", "").strip()
        if customer_email not in ("", "on"):
            raise RuntimeError("CUSTOMER_EMAIL must be 'on' or blank")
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
        vk = {n: env.get(n, "").strip() for n in ("VAPID_PUBLIC_KEY", "VAPID_PRIVATE_KEY", "VAPID_SUBJECT")}
        if any(vk.values()):
            missing = [n for n, v in vk.items() if not v]
            if missing:
                raise RuntimeError("Web Push settings are incomplete, missing " + ", ".join(missing))  # names only
            from app.services.push import valid_keys
            if not valid_keys(vk["VAPID_PUBLIC_KEY"], vk["VAPID_PRIVATE_KEY"]):
                raise RuntimeError("VAPID_PUBLIC_KEY and VAPID_PRIVATE_KEY are not a matching key pair")
            if not re.fullmatch(r"(mailto:[^@\s]+@[^@\s]+|https://[^\s]+)", vk["VAPID_SUBJECT"]):
                raise RuntimeError("VAPID_SUBJECT must be mailto:address or an https URL")
        resp = int(opt("A11Y_RESPONSE_DAYS", "14"))
        keep = int(opt("RETENTION_FILES_DAYS", "0"))
        if not 1 <= resp <= 90 or not 0 <= keep <= 3650:
            raise RuntimeError("A11Y_RESPONSE_DAYS must be 1..90 and RETENTION_FILES_DAYS 0..3650")
        site = {k: env.get(k, "").strip()[:120] for k in ("A11Y_COORDINATOR_NAME", "A11Y_COORDINATOR_EMAIL", "A11Y_COORDINATOR_PHONE", "A11Y_AUDIT_DATE",
                                                           "A11Y_UPDATED_DATE", "OPERATOR_NAME", "OPERATOR_EMAIL")}
        return cls(
            env=opt("ENV", "dev").lower(), a11y_name=site["A11Y_COORDINATOR_NAME"], a11y_email=site["A11Y_COORDINATOR_EMAIL"], a11y_phone=site["A11Y_COORDINATOR_PHONE"],
            a11y_audit_date=site["A11Y_AUDIT_DATE"], a11y_updated_date=site["A11Y_UPDATED_DATE"], a11y_response_days=resp,
            operator_name=site["OPERATOR_NAME"], operator_email=site["OPERATOR_EMAIL"], retention_files_days=keep,
            vapid_public_key=vk["VAPID_PUBLIC_KEY"], vapid_private_key=vk["VAPID_PRIVATE_KEY"], vapid_subject=vk["VAPID_SUBJECT"],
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
            live_voice=live_on, openai_live_model=live_model, live_voice_name=live_name, **live,
            messaging=opt("MESSAGING", "simulated").lower(),
            customer_email=customer_email == "on",
            **{n.lower(): env.get(n, "").strip() for n in ("TEXTME_USERNAME", "TEXTME_TOKEN", "TEXTME_SOURCE", "RESEND_API_KEY", "EMAIL_FROM", "MESSAGING_ALLOWLIST", "MESSAGE_HASH_KEY")},
            messaging_open=env.get("MESSAGING_OPEN", "").strip().lower() == "true",
            messaging_owner_cap=caps["MESSAGING_OWNER_DAILY_CAP"], messaging_global_cap=caps["MESSAGING_GLOBAL_DAILY_CAP"],
        )
