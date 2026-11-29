"""Settings from os.environ only. Secret fields are excluded from repr, so they never reach logs."""
import os
from dataclasses import dataclass, field
from urllib.parse import urlparse


@dataclass(frozen=True)
class Settings:
    supabase_url: str
    publishable_key: str = field(repr=False)
    secret_key: str = field(default="", repr=False)  # not used in round 1
    allowed_origins: tuple[str, ...] = ()
    trust_proxy: bool = False
    rate_limit_per_minute: int = 120
    request_timeout: float = 10.0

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

        url = need("SUPABASE_URL").rstrip("/")
        u = urlparse(url)
        if u.scheme not in ("http", "https") or not u.hostname or (u.scheme == "http" and u.hostname not in ("localhost", "127.0.0.1")):
            raise RuntimeError("SUPABASE_URL must be https (http only for localhost)")
        origins = tuple(o.strip().rstrip("/") for o in env.get("ALLOWED_ORIGINS", "").split(",") if o.strip())
        if "*" in origins:
            raise RuntimeError("ALLOWED_ORIGINS must list explicit origins")
        return cls(
            supabase_url=url,
            publishable_key=need("SUPABASE_PUBLISHABLE_KEY"),
            secret_key=env.get("SUPABASE_SECRET_KEY", ""),
            allowed_origins=origins,
            trust_proxy=env.get("TRUST_PROXY", "").lower() in ("1", "true", "yes"),
            rate_limit_per_minute=int(env.get("RATE_LIMIT_PER_MINUTE", "120")),
        )
