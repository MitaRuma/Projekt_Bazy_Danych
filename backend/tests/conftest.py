"""Testy integracyjne: prawdziwy PostgreSQL, osobna baza 'wypozyczalnia_test'.

Przed kazdym testem baza jest czyszczona (TRUNCATE) i ladowana seedem, wiec
testy sa niezalezne od siebie i nie dotykaja bazy deweloperskiej.
Wymagany dziala PostgreSQL (np. docker compose up -d db) z uzytkownikiem
majacym prawo CREATE DATABASE. Polaczenie administracyjne mozna zmienic
zmienna TEST_ADMIN_URL.
"""
import os
from pathlib import Path

import psycopg
import pytest

ROOT = Path(__file__).resolve().parents[2]
TEST_DB = "wypozyczalnia_test"
ADMIN_URL = os.getenv("TEST_ADMIN_URL", "postgresql://wypozyczalnia:wypozyczalnia@localhost:5432/postgres")
TEST_URL = ADMIN_URL.rsplit("/", 1)[0] + f"/{TEST_DB}"

# MUSI byc ustawione przed importem app (Settings czyta env przy imporcie)
os.environ["DATABASE_URL"] = TEST_URL.replace("postgresql://", "postgresql+psycopg://")
os.environ["JWT_SECRET"] = "testowy-sekret-testowy-sekret-testowy-123456"
os.environ["SCHEDULER_ENABLED"] = "false"


def _sql(name: str) -> str:
    return (ROOT / "db" / name).read_text(encoding="utf-8-sig")


@pytest.fixture(scope="session", autouse=True)
def baza_testowa():
    with psycopg.connect(ADMIN_URL, autocommit=True) as admin:
        admin.execute(f"DROP DATABASE IF EXISTS {TEST_DB} WITH (FORCE)")
        admin.execute(f"CREATE DATABASE {TEST_DB}")
    with psycopg.connect(TEST_URL, autocommit=True) as c:
        c.execute(_sql("schema.sql"))
    yield
    with psycopg.connect(ADMIN_URL, autocommit=True) as admin:
        admin.execute(f"DROP DATABASE IF EXISTS {TEST_DB} WITH (FORCE)")


@pytest.fixture(autouse=True)
def swieze_dane(baza_testowa):
    with psycopg.connect(TEST_URL, autocommit=True) as c:
        tabele = [r[0] for r in c.execute(
            "SELECT tablename FROM pg_tables WHERE schemaname = 'public'").fetchall()]
        c.execute("TRUNCATE " + ", ".join(tabele) + " RESTART IDENTITY CASCADE")
        c.execute(_sql("seed.sql"))


@pytest.fixture()
def sql():
    """Bezposrednie zapytania do bazy testowej (przygotowanie / weryfikacja stanu)."""
    def run(zapytanie, params=None, fetch=True):
        with psycopg.connect(TEST_URL, autocommit=True) as c:
            cur = c.execute(zapytanie, params)
            return cur.fetchall() if fetch and cur.description else None
    return run


@pytest.fixture(scope="session")
def client(baza_testowa):
    from fastapi.testclient import TestClient
    from app.main import app
    with TestClient(app) as c:
        yield c


def _naglowek(client, login):
    r = client.post("/auth/login", data={"username": login, "password": "haslo123"})
    assert r.status_code == 200, r.text
    return {"Authorization": "Bearer " + r.json()["access_token"]}


@pytest.fixture()
def pracownik(client):
    return _naglowek(client, "akowalska")


@pytest.fixture()
def jan(client):      # klient z nieoplacona kara (seed)
    return _naglowek(client, "jwisniewski")


@pytest.fixture()
def maria(client):    # klient bez zaleglosci
    return _naglowek(client, "mzielinska")


@pytest.fixture()
def tomasz(client):   # pierwszy w kolejce na Pulp Fiction (seed)
    return _naglowek(client, "tlewandowski")
