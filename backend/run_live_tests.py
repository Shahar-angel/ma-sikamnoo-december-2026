"""Runs the opt-in live tests against a real Supabase project without anyone having to display the settings file.

    python run_live_tests.py [path-to-settings-file]

It reads KEY=VALUE lines from the file (default: the settings file next to this script) into os.environ in this
process only, never overriding variables that are already set, and prints only the NAMES of missing variables.
Values are never printed. Run it from the backend folder with the venv's python."""
import os
import sys
from pathlib import Path

from app.core.envfile import DEV_REF, load  # noqa: F401 - re-exported: tests and run_local.py import them from here

REQUIRED = ("SUPABASE_URL", "SUPABASE_PUBLISHABLE_KEY", "SUPABASE_SECRET_KEY", "PORTAL_BASE_URL")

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
