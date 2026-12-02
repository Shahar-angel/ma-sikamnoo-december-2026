"""Runs the opt-in live tests against a real Supabase project without anyone having to display the settings file.

    python run_live_tests.py [path-to-settings-file]

It reads KEY=VALUE lines from the file (default: the settings file next to this script) into os.environ in this
process only, never overriding variables that are already set, and prints only the NAMES of missing variables.
Values are never printed. Run it from the backend folder with the venv's python."""
import os
import sys
from pathlib import Path

REQUIRED = ("SUPABASE_URL", "SUPABASE_PUBLISHABLE_KEY", "SUPABASE_SECRET_KEY", "PORTAL_BASE_URL")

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


def main() -> int:
    here = Path(__file__).resolve().parent
    load(Path(sys.argv[1]) if len(sys.argv) > 1 else here / ".env")
    missing = [k for k in REQUIRED if not os.environ.get(k)]
    if missing:
        print("missing settings:", ", ".join(missing))
        return 2
    if f"//{DEV_REF}." not in os.environ["SUPABASE_URL"]:  # the rows it writes cannot be deleted
        print("refused: SUPABASE_URL is not the DEV project")
        return 2
    os.environ["LIVE_SUPABASE"] = "1"
    import pytest
    os.chdir(here)
    return pytest.main(["tests/live", "-q", "-rsf", "--tb=line", "--assert=plain", "-p", "no:cacheprovider"])


if __name__ == "__main__":
    sys.exit(main())
