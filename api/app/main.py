"""
FashionVistar API.

    uvicorn app.main:app --reload

Interactive docs: http://127.0.0.1:8000/docs
"""

import logging
import os
from contextlib import asynccontextmanager

import pymysql
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from app import __version__
from app.config import settings
from app.db import get_db
from app.routers import affiliate, auth, catalog, tryon

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger("fashionvistar")

def run_startup_migrations() -> None:
    """
    Bring the database up to date every time the API starts, so it works on
    hosts where no build command or shell is available (e.g. Render's free
    plan). Both steps are safe to repeat: migrate only adds/widens, and the
    seed only runs on a database that was never seeded. A failure is logged
    and the API still starts, so /health can report what is wrong.
    Startup never changes is_active, so products the owner switches on or
    off in the database stay that way across restarts.
    Set AUTO_MIGRATE=0 to turn all of this off.
    """
    if os.getenv("AUTO_MIGRATE", "1") == "0":
        return
    from scripts import manage

    try:
        manage.migrate()
        if manage.already_seeded():
            logger.info("Startup: database already seeded")
        else:
            manage.seed(include_myntra=True, include_demo=False)
    except (Exception, SystemExit) as exc:  # noqa: BLE001 - migrate exits with a message on bad data
        logger.error("Startup migration failed: %s", exc)


@asynccontextmanager
async def lifespan(_: FastAPI):
    run_startup_migrations()
    yield


app = FastAPI(
    title="FashionVistar API",
    version=__version__,
    description="Catalog, try-on models, auth and affiliate redirects for FashionVistar.",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=settings.cors_origins != ["*"],
    allow_methods=["GET", "POST", "PATCH", "DELETE"],
    allow_headers=["*"],
)

app.include_router(catalog.router)
app.include_router(auth.router)
app.include_router(affiliate.router)
app.include_router(tryon.router)

# Product and model photos that live with the API (paths stored in the DB
# like "products/men/shirt1.jpg" are served from here).
settings.media_dir.mkdir(parents=True, exist_ok=True)
app.mount("/media", StaticFiles(directory=settings.media_dir), name="media")


# Database problems are answered here (inside the CORS middleware) so the
# browser still sees a readable JSON error instead of a CORS failure, and the
# Render log shows exactly what went wrong.
# MySQL error numbers that mean "can't reach or log in to the database":
# 2003 can't connect (host/IP not allowed in Hostinger Remote MySQL),
# 1045/1044 access denied (wrong DB_USER / DB_PASSWORD / DB_NAME), 2006/2013 connection lost.
CONNECTION_ERRORS = {1044, 1045, 2002, 2003, 2005, 2006, 2013}


@app.exception_handler(pymysql.err.OperationalError)
async def database_unavailable(request: Request, exc: pymysql.err.OperationalError):
    if exc.args and exc.args[0] not in CONNECTION_ERRORS:
        # PyMySQL also reports schema problems such as (1054) unknown column as
        # OperationalError: those mean `python -m scripts.manage migrate` is needed.
        return await database_error(request, exc)
    logger.error("Database unavailable on %s %s: %s", request.method, request.url.path, exc)
    return JSONResponse(status_code=503, content={"detail": "Database is unavailable, please try again shortly"})


@app.exception_handler(pymysql.err.MySQLError)
async def database_error(request: Request, exc: pymysql.err.MySQLError):
    # e.g. (1146) table doesn't exist / (1054) unknown column: run `python -m scripts.manage migrate`
    logger.error("Database error on %s %s: %s (run `python -m scripts.manage migrate`?)", request.method, request.url.path, exc)
    return JSONResponse(status_code=500, content={"detail": "Database error"})


@app.get("/", tags=["health"], summary="Service info")
def root():
    return {"status": "ok", "message": "FashionVistar API is running", "version": __version__, "docs": "/docs"}


@app.get("/health", tags=["health"], summary="Database check")
def health():
    try:
        with get_db() as cur:
            cur.execute("SELECT 1 AS ok")
            cur.fetchone()
        database = "ok"
    except Exception as exc:  # noqa: BLE001 - report any DB failure as unhealthy
        logger.warning("Health check DB failure: %s", exc)
        # Only the MySQL error number (e.g. 2003, 1045, 1146), never the message,
        # which can contain the DB user name.
        code = exc.args[0] if getattr(exc, "args", None) else None
        database = f"unavailable (MySQL error {code})" if isinstance(code, int) else "unavailable"
    status = 200 if database == "ok" else 503
    return JSONResponse(status_code=status, content={"status": "ok" if status == 200 else "degraded", "database": database})
