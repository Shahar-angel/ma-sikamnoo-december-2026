"""Live smoke test of the transcription: one real recording in, the Hebrew text out (a real, paid call).

    python tests/live/stt_smoke.py <recording.webm|ogg|m4a|wav> [path-to-settings-file]

Run it from the backend folder with the venv's python. Say a short Hebrew sentence into any recorder and pass the file. The key is read from the
settings file (default backend/.env) or the environment into this process only and is never printed; only the text, its size and the model name are.
Without a recording or a key it says so and exits: nothing is faked."""
import asyncio
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from app.services import files, stt  # noqa: E402
from run_live_tests import load  # noqa: E402


async def main() -> int:
    if len(sys.argv) < 2 or not Path(sys.argv[1]).is_file():
        print("usage: stt_smoke.py <recording file> [settings file]  (no recording given: not run)")
        return 2
    load(Path(sys.argv[2]) if len(sys.argv) > 2 else Path(__file__).resolve().parents[2] / ".env")
    if not os.environ.get("OPENAI_API_KEY"):
        print("OPENAI_API_KEY is not set: not run")
        return 2
    data = Path(sys.argv[1]).read_bytes()
    found = files.detect(data[:32])
    if len(data) > stt.MAX_AUDIO or not found or found[0] not in stt.ALLOWED:
        print(f"the file is not an accepted recording (type/size): {len(data)} bytes")
        return 2
    model = os.environ.get("OPENAI_STT_MODEL", "").strip() or stt.STT_DEFAULT
    text = await stt.Stt(os.environ["OPENAI_API_KEY"], model).transcribe(data, found[0])
    print(f"model={model} bytes={len(data)} type={found[0]}\ntext: {text}")
    return 0 if text else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
