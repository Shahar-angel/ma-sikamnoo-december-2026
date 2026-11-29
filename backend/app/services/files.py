"""File type by content (magic bytes) against the bucket's allowlist. The declared type and the name are never trusted."""
import re

MAX_FILE = 25 * 1024 * 1024  # same as the bucket's file_size_limit
MAX_REQUEST = MAX_FILE + 64 * 1024  # multipart framing on top of the file


def detect(h: bytes) -> tuple[str, str] | None:
    """(mime, extension) for the allowed types, else None."""
    if h[:3] == b"\xff\xd8\xff":
        return "image/jpeg", "jpg"
    if h[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png", "png"
    if h[:4] == b"RIFF" and h[8:12] == b"WEBP":
        return "image/webp", "webp"
    if h[:4] == b"RIFF" and h[8:12] == b"WAVE":
        return "audio/wav", "wav"
    if h[:4] == b"OggS":
        return "audio/ogg", "ogg"
    if h[:4] == b"\x1aE\xdf\xa3":
        return "audio/webm", "webm"
    if h[4:8] == b"ftyp":
        return "audio/mp4", "m4a"
    if h[:3] == b"ID3" or (len(h) > 1 and h[0] == 0xFF and h[1] & 0xE0 == 0xE0):
        return "audio/mpeg", "mp3"
    if h[:5] == b"%PDF-":
        return "application/pdf", "pdf"
    return None


_BAD = re.compile(r"[\x00-\x1f\x7f<>:\"|?*\\/]")


def clean_name(raw: str | None) -> str:
    """Display metadata only: last path component, no control or markup characters, length capped."""
    name = _BAD.sub("_", (raw or "").replace("\\", "/").rsplit("/", 1)[-1]).strip(" .")
    return name[:120] or "file"
