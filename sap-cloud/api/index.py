"""Vercel Python Serverless entrypoint for SAP-Cloud FastAPI backend."""

from pathlib import Path
import sys

_ROOT = Path(__file__).resolve().parents[1]
_BACKEND = str(_ROOT / "backend")
_SHARED = str(_ROOT / "shared" / "python")

for _p in (_BACKEND, _SHARED):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from app.main import app  # noqa: E402,F401
