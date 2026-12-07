import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

from dump_routes import render  # noqa: E402

from app.main import app  # noqa: E402


def test_routes_md_matches_live_app():
    assert (ROOT / "ROUTES.md").read_text() == render(app), "run scripts/dump_routes.py"
