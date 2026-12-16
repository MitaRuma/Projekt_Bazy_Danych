# Wypożyczalnia filmów — baza danych + backend (etap 3)

Dimitrije Vlajsević 284164, Jakub Pogorzelski 284179 · Bazy Danych 2026/2027, grupa WT TP 17:05

Aplikacja webowa wypożyczalni filmów na nośnikach fizycznych (DVD / Blu-ray / 4K).
**Stack:** PostgreSQL 16 · Python 3.12 · FastAPI · SQLAlchemy (surowy SQL przez `text()`) · JWT (argon2id) · APScheduler.

## Uruchomienie

```bash
# 1. baza (schemat + dane testowe ładują się automatycznie przy pierwszym starcie)
docker compose up -d db

# 2. backend
cd backend
python -m venv venv && source venv/bin/activate        # Windows: venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env                                    # ustaw własny JWT_SECRET (min. 32 znaki)
uvicorn app.main:app --reload
```

* Swagger UI: <http://localhost:8000/docs> (przycisk **Authorize** → login + hasło)
* Prosty interfejs demonstracyjny: <http://localhost:8000/>
* Reset bazy do stanu początkowego: `docker compose down -v && docker compose up -d db`

> Jeśli wolumen `pgdata` powstał przed dodaniem indeksu `pg_trgm`, wykonaj reset jak wyżej
> (albo ręcznie: `CREATE EXTENSION pg_trgm; CREATE INDEX idx_film_tytul_trgm ON film USING gin (tytul gin_trgm_ops);`).

### Konta testowe (hasło: `haslo123`)

| login | rola | uwagi |
|---|---|---|
| `akowalska`, `pnowak` | pracownik | |
| `jwisniewski` | klient | ma nieopłaconą karę → nie może wypożyczać |
| `mzielinska` | klient | czysty klient, ma aktywne wypożyczenie Pulp Fiction |
| `tlewandowski` | klient | 1. w kolejce na Pulp Fiction, ma przydzielony egzemplarz Barbie |
| `kwojcik` | klient | 2. w kolejce na Pulp Fiction, zaległy zwrot |

## Testy

Testy integracyjne działają na **prawdziwym PostgreSQL** w osobnej bazie `wypozyczalnia_test`
(tworzonej i usuwanej automatycznie; przed każdym testem tabele są czyszczone i ładowany jest `seed.sql`).

```bash
docker compose up -d db
cd backend && pip install -r requirements-dev.txt
pytest
```

Pokrywają m.in.: T1–T5, współbieżne wypożyczenie ostatniego egzemplarza, przydział nośnika z kolejki,
uszkodzony nośnik, kary (naliczanie cykliczne, nadpisanie przy zwrocie, kary opłacone), płatności,
CRUD katalogu, uprawnienia ról oraz walidacje.

## Transakcje (etap 2) → implementacja

| Id | Opis | Endpoint | Plik |
|---|---|---|---|
| T1 | wyszukiwanie filmów (filtry opcjonalne) | `GET /filmy` | `katalog.py` |
| T2 | złożenie zamówienia (blokada `FOR UPDATE SKIP LOCKED`) | `POST /wypozyczenia` | `wypozyczenia.py` |
| T3 | zapis do kolejki + pozycja (`ROW_NUMBER`) | `POST /rezerwacje` | `rezerwacje.py` |
| T4 | zwrot nośnika, kara, przydział z kolejki | `POST /wypozyczenia/{id}/zwrot`, `POST /wypozyczenia/zwrot-po-numerze` | `wypozyczenia.py`, `kolejka.py` |
| T5 | cykliczne naliczanie kar | harmonogram codziennie + `POST /admin/nalicz-kary`; procedura `sp_nalicz_kary()` | `kary.py`, `scheduler.py` |

Każdy endpoint to jedna transakcja: `get_db` robi `commit` po sukcesie i `rollback` przy wyjątku.
Błędy bazy (`UNIQUE`, `FK`, `CHECK`, `NOT NULL`) są mapowane na 409/422 zamiast 500.

## Endpointy

**Publiczne:** `GET /filmy`, `GET /filmy/{id}`, `GET /filmy/{id}/oceny`, `GET /gatunki`, `GET /formaty`, `POST /auth/rejestracja`, `POST /auth/login`

**Klient:** `POST /wypozyczenia`, `GET /wypozyczenia/moje`, `POST /rezerwacje`, `GET /rezerwacje/moje`, `DELETE /rezerwacje/{id}`,
`GET/POST /adresy`, `PUT/DELETE /adresy/{id}`, `GET /kary/moje`, `PUT/DELETE /filmy/{id}/ocena`

**Pracownik:**
* operacje: `GET /wypozyczenia`, `PATCH /wypozyczenia/{id}/status`, `POST /wypozyczenia/{id}/zwrot`, `POST /wypozyczenia/zwrot-po-numerze`, `POST /platnosci`, `GET /platnosci/sprzedaz`
* widoki: `GET /pracownik/do-przygotowania`, `/do-wyslania`, `/zalegle`, `/kolejka/{id_film}`, `/wypozyczenia/po-numerze/{numer}`
* katalog (`/admin/...`): CRUD dla `filmy`, `nosniki`, `osoby`, `gatunki`, `dystrybutorzy`, `formaty` (cennik)

Usuwanie jest **miękkie** (`is_active = false`), bo rekordy są powiązane z historią wypożyczeń.

## Reguły biznesowe w kodzie

* klient z nieopłaconą karą nie wypożyczy (ścieżka 4a); kara jest płatna dopiero po zwrocie (wtedy kwota jest ostateczna),
* cena i stawka kary są zamrażane w wypożyczeniu — zmiana cennika nie zmienia historii,
* nośnik przydzielony z rezerwacji może wypożyczyć tylko rezerwujący; uszkodzony nośnik nie trafia do kolejki,
* nowy lub naprawiony nośnik jest od razu przydzielany osobie z kolejki,
* oceniać można tylko film wypożyczony i zwrócony; jedna ocena na film (upsert),
* konta pracowników zakłada administrator w bazie — rejestracja przez API zawsze daje rolę `klient`.

## Struktura

```
db/schema.sql, db/seed.sql     tabele, indeksy, triggery updated_at, widoki, procedura sp_nalicz_kary
backend/app/                   moduły FastAPI (po jednym na obszar)
backend/tests/                 testy integracyjne (pytest)
docker-compose.yml             PostgreSQL 16 z automatycznym schematem i seedem
```
