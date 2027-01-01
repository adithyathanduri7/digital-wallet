"""Vercel serverless entrypoint for the Digital Wallet FastAPI application."""

import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.config import settings
from app.db import Base, engine
from app.main import create_app
from mangum import Mangum

app = create_app()

# Serverless has no startup migration step; create_all(checkfirst=True) is idempotent.
if settings.init_db_on_startup:
    Base.metadata.create_all(bind=engine)

handler = Mangum(app, lifespan="off")
