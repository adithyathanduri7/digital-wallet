"""Vercel ASGI entrypoint for the Digital Wallet FastAPI application.

Vercel Functions do not run FastAPI startup lifespan hooks on cold starts, so
the database schema is created here at import time when startup initialization
is enabled. ``Base.metadata.create_all`` is idempotent (checkfirst=True).
"""

from app.config import settings
from app.db import Base, engine
from app.main import app as app

if settings.init_db_on_startup or settings.is_sqlite:
    Base.metadata.create_all(bind=engine)
