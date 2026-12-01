"""Initialize storage and optional demo fixtures before reporting readiness."""
from contextlib import asynccontextmanager
import logging

from src.cache import client
from src.config import settings
from src.database import migrate, pool


@asynccontextmanager
async def lifespan(_app):
    settings.validate()
    pool.open(wait=True)
    try:
        migrate()
        if settings.seed_demo:
            from scripts.seed_demo import seed
            try:
                seed()
            except Exception:
                logging.getLogger(__name__).exception("Demo seed failed")
        yield
    finally:
        client.close()
        pool.close()
