"""
Tests run against a real MySQL/MariaDB database (the API's SQL is MySQL
specific, so a fake would hide real bugs). Point them at an EMPTY database
that may be wiped:

    TEST_DB_HOST=127.0.0.1 TEST_DB_USER=root TEST_DB_PASSWORD=... TEST_DB_NAME=fv_test pytest
"""

import os

import pytest

if not os.getenv("TEST_DB_NAME"):
    pytest.exit("Set TEST_DB_HOST/TEST_DB_USER/TEST_DB_PASSWORD/TEST_DB_NAME to run the tests", returncode=1)

for key in ("HOST", "PORT", "USER", "PASSWORD", "NAME"):
    value = os.getenv(f"TEST_DB_{key}")
    if value is not None:
        os.environ[f"DB_{key}"] = value
os.environ["APP_ENV"] = "test"
os.environ["PUBLIC_BASE_URL"] = "https://api.example.test"
os.environ["JWT_SECRET_KEY"] = "test-secret"

from fastapi.testclient import TestClient  # noqa: E402

from app.db import connect  # noqa: E402
from app.main import app  # noqa: E402
from scripts import manage  # noqa: E402


def drop_all_tables() -> None:
    conn = connect()
    try:
        with conn.cursor() as cur:
            cur.execute("SET FOREIGN_KEY_CHECKS = 0")
            cur.execute("SHOW TABLES")
            for row in cur.fetchall():
                cur.execute(f"DROP TABLE `{next(iter(row.values()))}`")
            cur.execute("SET FOREIGN_KEY_CHECKS = 1")
        conn.commit()
    finally:
        conn.close()


@pytest.fixture(scope="session", autouse=True)
def database():
    drop_all_tables()
    manage.migrate()
    manage.seed(include_myntra=True)
    yield


@pytest.fixture(scope="session")
def client():
    return TestClient(app)


@pytest.fixture
def db_cursor():
    conn = connect()
    try:
        with conn.cursor() as cur:
            yield cur
        conn.commit()
    finally:
        conn.close()
