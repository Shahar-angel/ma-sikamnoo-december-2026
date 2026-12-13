"""Reads KEY=VALUE lines of a settings file into os.environ (never overriding, never printing values). Shared by the local runners; the image carries only this."""
import os
from pathlib import Path

DEV_REF = "pajomwwlmijtmqqgpjzk"


def load(path: Path) -> None:
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key, value = key.strip().removeprefix("export ").strip(), value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        if key and key not in os.environ:
            os.environ[key] = value
