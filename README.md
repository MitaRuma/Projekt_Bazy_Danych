# Wypożyczalnia filmów (etap 3)

Dimitrije Vlajsević 284164, Jakub Pogorzelski 284179 · Bazy Danych 2026/2027, grupa WT TP 17:05

Aplikacja webowa wypożyczalni filmów na nośnikach fizycznych (DVD / Blu-ray / 4K).

**Stack:** PostgreSQL 16 (Docker) · Python 3.12+ · FastAPI · SQLAlchemy (surowy SQL przez `text()`) · JWT + argon2id · APScheduler · pytest

---

## Spis treści

1. [Wymagania](#wymagania)
2. [Pierwsze uruchomienie](#pierwsze-uruchomienie)
3. [Codzienna praca](#codzienna-praca)
4. [Konta testowe](#konta-testowe)
5. [Konfiguracja (`.env`)](#konfiguracja-env)
6. [Podgląd bazy danych](#podgląd-bazy-danych)
7. [Testy](#testy)
8. [Najczęstsze problemy](#najczęstsze-problemy)
9. [Transakcje (etap 2) → implementacja](#transakcje-etap-2--implementacja)
10. [Obieg zamówienia](#obieg-zamówienia)
11. [Endpointy](#endpointy)
12. [Reguły biznesowe w kodzie](#reguły-biznesowe-w-kodzie)
13. [Struktura projektu](#struktura-projektu)

---

## Wymagania

| Narzędzie | Wersja | Uwagi |
|---|---|---|
| [Docker Desktop](https://www.docker.com/products/docker-desktop/) | aktualna | na Windowsie wymaga WSL 2 (patrz [problemy](#najczęstsze-problemy)) |
| [Python](https://www.python.org/downloads/) | 3.12 lub nowszy | na Windowsie zaznacz w instalatorze **„Add python.exe to PATH”** |
| Git / GitHub Desktop | dowolna | do pobrania repozytorium |

Docker Desktop musi być **uruchomiony** (status *Engine running*) przed wydaniem poleceń `docker compose`.

## Pierwsze uruchomienie

Wszystkie polecenia wpisuje się w terminalu otwartym w głównym folderze repozytorium
(tam, gdzie leży `docker-compose.yml`). Na Windowsie: prawy przycisk w folderze → **Otwórz w terminalu**.

### 1. Baza danych

```bash
docker compose up -d db
docker compose logs db
```

Przy pierwszym starcie schemat (`db/schema.sql`) i dane testowe (`db/seed.sql`) ładują się automatycznie.
W logach powinny pojawić się wpisy `running /docker-entrypoint-initdb.d/01_schema.sql` i `02_seed.sql`
bez słowa `ERROR`, a na końcu `database system is ready to accept connections`.

### 2. Środowisko Pythona

```bash
cd backend
python -m venv venv
```

Aktywacja środowiska:

| System | Polecenie |
|---|---|
| Windows (PowerShell) | `venv\Scripts\Activate.ps1` |
| Windows (cmd) | `venv\Scripts\activate.bat` |
| macOS / Linux | `source venv/bin/activate` |

Po aktywacji na początku linii pojawia się `(venv)`. Następnie:

```bash
pip install -r requirements-dev.txt
```

> Na Windowsie PowerShell może zgłosić *„running scripts is disabled on this system”* –
> rozwiązanie w sekcji [Najczęstsze problemy](#najczęstsze-problemy).

### 3. Plik `.env`

Aplikacja wymaga sekretu do podpisywania tokenów JWT (min. 32 znaki). Najprościej wygenerować go poleceniem
(w folderze `backend`, działa tak samo na każdym systemie):

```bash
python -c "import secrets; open('.env','w').write('JWT_SECRET='+secrets.token_urlsafe(48)+'\n')"
```

Pozostałe opcje są opisane w `backend/.env.example` i w sekcji [Konfiguracja](#konfiguracja-env).
Plik `.env` jest w `.gitignore` – **nie commituj go**.

> Nie twórz `.env` przez `echo ... > .env` w Windows PowerShell 5.1 – zapisuje plik w UTF-16
> i aplikacja go nie odczyta.

### 4. Serwer

```bash
uvicorn app.main:app --reload
```

Gdy w terminalu pojawi się `Application startup complete`:

| Adres | Co to jest |
|---|---|
| <http://localhost:8000/docs> | Swagger UI – przycisk **Authorize** → login + hasło z [kont testowych](#konta-testowe) |
| <http://localhost:8000/redoc> | ta sama dokumentacja API w formie do czytania |
| <http://localhost:8000/> | prosty interfejs demonstracyjny |
| <http://localhost:8000/health> | sprawdzenie połączenia z bazą (`{"status":"ok"}`) |

## Codzienna praca

```bash
# start (Docker Desktop musi być uruchomiony)
docker compose up -d db
cd backend
venv\Scripts\Activate.ps1          # macOS / Linux: source venv/bin/activate
uvicorn app.main:app --reload

# stop
Ctrl+C                             # zatrzymuje serwer
docker compose stop                # zatrzymuje bazę (dane zostają)

# reset bazy do stanu początkowego (kasuje wszystkie zmiany w danych!)
docker compose down -v
docker compose up -d db
```

Reset jest też potrzebny po każdej zmianie w `db/schema.sql` lub `db/seed.sql` –
skrypty inicjalizacyjne uruchamiają się tylko przy pustym wolumenie.

## Konta testowe

Hasło do wszystkich kont: **`haslo123`**. Logować się można loginem albo e-mailem.

| login | rola | uwagi |
|---|---|---|
| `akowalska`, `pnowak` | pracownik | |
| `jwisniewski` | klient | ma nieopłaconą karę → nie może wypożyczać |
| `mzielinska` | klient | czysty klient, ma aktywne wypożyczenie Pulp Fiction (kurier za pobraniem), adres dostawy |
| `tlewandowski` | klient | 1. w kolejce na Pulp Fiction, ma przydzielony egzemplarz Barbie (przydział wygasa 22 h po starcie bazy), zamówienie kurierem w przygotowaniu |
| `kwojcik` | klient | 2. w kolejce na Pulp Fiction, zaległy zwrot |

Konta pracowników zakłada się bezpośrednio w bazie – rejestracja przez API (`POST /auth/rejestracja`)
zawsze tworzy konto klienta.

## Konfiguracja (`.env`)

Plik `backend/.env` (wzór: `backend/.env.example`). Nazwy zmiennych nie rozróżniają wielkości liter.

| Zmienna | Domyślnie | Opis |
|---|---|---|
| `JWT_SECRET` | — (wymagana) | sekret do podpisywania tokenów, min. 32 znaki |
| `DATABASE_URL` | `postgresql+psycopg://wypozyczalnia:wypozyczalnia@localhost:5432/wypozyczalnia` | połączenie z bazą |
| `KOSZT_DOSTAWY_KURIER` | `12.00` | koszt dostawy doliczany przy odbiorze kurierem (zł) |
| `MAX_DNI_WYPOZYCZENIA` | `7` | maksymalna liczba dni jednego wypożyczenia |
| `MAX_AKTYWNYCH_WYPOZYCZEN` | `5` | ile niezakończonych wypożyczeń może mieć naraz jeden klient |
| `PLATNOSC_ONLINE_MINUTY` | `15` | czas na opłacenie zamówienia z płatnością online, potem anulowanie |
| `ODBIOR_W_PUNKCIE_GODZINY` | `48` | czas na odbiór zamówienia gotowego w punkcie, potem anulowanie |
| `REZERWACJA_GODZINY` | `24` | czas na zamówienie egzemplarza przydzielonego z kolejki, potem przechodzi dalej |
| `SCHEDULER_ENABLED` | `true` | zadania automatyczne: naliczanie kar (codziennie) i pilnowanie terminów (co minutę) |
| `KARY_GODZINA`, `KARY_MINUTA` | `0`, `5` | o której (czas lokalny komputera z serwerem) uruchamia się naliczanie kar |

## Podgląd bazy danych

Konsola SQL w kontenerze:

```bash
docker exec -it wypozyczalnia psql -U wypozyczalnia -d wypozyczalnia
```

Przydatne polecenia: `\dt` (lista tabel), `\dv` (widoki), `\d film` (struktura tabeli), `\q` (wyjście).

Program graficzny (DBeaver, pgAdmin, DataGrip):

| Pole | Wartość |
|---|---|
| Host / port | `localhost` / `5432` |
| Baza | `wypozyczalnia` |
| Użytkownik / hasło | `wypozyczalnia` / `wypozyczalnia` |

## Testy

Testy integracyjne działają na **prawdziwym PostgreSQL** w osobnej bazie `wypozyczalnia_test`
(tworzonej i usuwanej automatycznie; przed każdym testem tabele są czyszczone i ładowany jest `seed.sql`).
Baza deweloperska nie jest dotykana.

```bash
docker compose up -d db
cd backend                          # z aktywnym venv
pytest
```

Oczekiwany wynik: `68 passed`. Testy pokrywają m.in.: T1–T5, współbieżne wypożyczenie ostatniego egzemplarza,
przydział nośnika z kolejki, uszkodzony nośnik, kary (naliczanie cykliczne, nadpisanie przy zwrocie, kary opłacone),
obie ścieżki zamówienia (kurier / punkt) i anulowanie, płatności online i na miejscu, limity (7 dni, 5 wypożyczeń),
automatyczne anulowanie i wygasanie rezerwacji, ograniczenia `CHECK` / `UNIQUE` w bazie, CRUD katalogu,
uprawnienia ról oraz walidacje.

Jeśli baza działa na innym porcie niż 5432, ustaw przed `pytest` adres połączenia administracyjnego:

```powershell
$env:TEST_ADMIN_URL = "postgresql://wypozyczalnia:wypozyczalnia@localhost:5433/postgres"   # PowerShell
```
```bash
export TEST_ADMIN_URL="postgresql://wypozyczalnia:wypozyczalnia@localhost:5433/postgres"  # macOS / Linux
```

## Najczęstsze problemy

| Objaw | Rozwiązanie |
|---|---|
| Docker Desktop: **„WSL not installed”** | PowerShell jako administrator → `wsl --install --no-distribution` → restart komputera |
| Docker / WSL: **„Virtualization is not enabled”** | włącz wirtualizację w BIOS/UEFI (*Intel VT-x* lub *AMD SVM*) |
| `docker: command not found` / błąd połączenia z Dockerem | uruchom Docker Desktop i poczekaj na *Engine running* |
| PowerShell: **„running scripts is disabled on this system”** przy aktywacji venv | jednorazowo: `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` (albo tylko dla bieżącego okna: `Set-ExecutionPolicy -Scope Process Bypass`) |
| `python` nie jest rozpoznawany | przeinstaluj Pythona z opcją „Add python.exe to PATH” albo użyj `py` zamiast `python` |
| Serwer nie startuje: **`jwt_secret Field required`** | brak pliku `backend/.env` – patrz [krok 3](#3-plik-env) |
| Serwer nie startuje: **`JWT_SECRET musi miec co najmniej 32 znaki`** | sekret w `.env` jest za krótki – wygeneruj go ponownie poleceniem z kroku 3 |
| **Port 5432 jest zajęty** (lokalnie zainstalowany PostgreSQL) | w `docker-compose.yml` zmień `"5432:5432"` na `"5433:5432"`, w `.env` dodaj `DATABASE_URL=postgresql+psycopg://wypozyczalnia:wypozyczalnia@localhost:5433/wypozyczalnia`, przed testami ustaw `TEST_ADMIN_URL` (sekcja [Testy](#testy)) |
| Błąd o braku `pg_trgm` / indeksu `idx_film_tytul_trgm` | wolumen powstał ze starszej wersji schematu – zrób reset bazy (`docker compose down -v && docker compose up -d db`) |
| Dane w bazie „się pomieszały” po testach ręcznych | reset bazy jak wyżej |

## Transakcje (etap 2) → implementacja

| Id | Opis | Endpoint | Plik |
|---|---|---|---|
| T1 | wyszukiwanie filmów (filtry opcjonalne) | `GET /filmy` | `katalog.py` |
| T2 | złożenie zamówienia (blokada `FOR UPDATE SKIP LOCKED`) | `POST /wypozyczenia` | `wypozyczenia.py` |
| T3 | zapis do kolejki + pozycja (`ROW_NUMBER`) | `POST /rezerwacje` | `rezerwacje.py` |
| T4 | zwrot nośnika, kara, przydział z kolejki | `POST /wypozyczenia/{id}/zwrot`, `POST /wypozyczenia/zwrot-po-numerze` | `wypozyczenia.py`, `kolejka.py` |
| T5 | cykliczne naliczanie kar | harmonogram codziennie + `POST /admin/nalicz-kary`; procedura `sp_nalicz_kary()` | `kary.py`, `scheduler.py` |
| – | pilnowanie terminów: anulowanie nieopłaconych / nieodebranych zamówień, wygasanie przydzielonych rezerwacji | harmonogram co minutę + `POST /admin/anuluj-przeterminowane`, `POST /admin/wygas-rezerwacje` | `zadania.py`, `scheduler.py` |

Każdy endpoint to jedna transakcja: `get_db` robi `commit` po sukcesie i `rollback` przy wyjątku.
Błędy bazy (`UNIQUE`, `FK`, `CHECK`, `NOT NULL`) są mapowane na 409/422 zamiast 500.

## Obieg zamówienia

Przy zamówieniu klient wybiera sposób odbioru, a przy kurierze także sposób płatności:

| Ścieżka | Statusy wypożyczenia | Płatność |
|---|---|---|
| kurier, płatność online | `oczekuje_na_platnosc` → `w_przygotowaniu` → `wyslano` → `dostarczono` → `zwrocono` | z góry, online (BLIK / karta); bez płatności w ciągu 15 min zamówienie jest anulowane |
| kurier, za pobraniem | `w_przygotowaniu` → `wyslano` → `dostarczono` → `zwrocono` | u kuriera; rejestrowana automatycznie przy `dostarczono` (metoda `przy_odbiorze`) |
| odbiór w punkcie | `w_przygotowaniu` → `gotowe_do_odbioru` → `odebrano` → `zwrocono` | w punkcie przy odbiorze (gotówka / karta); nieodebrane w ciągu 48 h jest anulowane |

* Kolejne kroki ustawia pracownik: `PATCH /wypozyczenia/{id}/status`. Przejście do `w_przygotowaniu` po płatności online
  robi system, a `zwrocono` ustawia wyłącznie zwrot (T4).
* **Termin zwrotu liczy się od wydania nośnika** (`dostarczono` / `odebrano`) – wtedy ustawiane są
  `data_wypozyczenia` i `termin_zwrotu = data_wypozyczenia + liczba_dni`. Klient nie traci dni na dostawę.
* **Anulowanie** (`POST /wypozyczenia/{id}/anuluj`) jest możliwe do momentu wysyłki lub wydania – przez klienta
  (własne zamówienie), pracownika albo system (po upływie czasu). Nośnik wraca do kolejki albo puli,
  a płatność online jest zwracana (status `zwrocona`).

Statusy nośnika: `dostepny`, `wypozyczony`, `zarezerwowany` (przydzielony osobie z kolejki), `uszkodzony`, `wycofany`.
Statusy rezerwacji: `oczekujaca` → `przydzielona` → `zrealizowana` albo `anulowana` / `wygasla`
(przydzielony egzemplarz trzeba zamówić w ciągu 24 h, potem przechodzi do następnej osoby w kolejce).

### Płatności

| Kategoria | Wartości |
|---|---|
| typ (czego dotyczy) | `wypozyczenie`, `kara` – kolumna wyliczana z kluczy obcych |
| kanał | `online` (klient, bez pracownika) albo `na_miejscu` (rejestruje pracownik) |
| metoda | online: `blik`, `karta_online`; na miejscu: `gotowka`, `karta`, `przy_odbiorze` (pobranie) |
| status | online: `oczekujaca` → `zrealizowana` / `nieudana`; po anulowaniu opłaconego zamówienia `zwrocona` |

Bramka płatnicza jest **symulowana**: `POST /platnosci/online` rozpoczyna płatność, a `POST /platnosci/{id}/symuluj`
z wynikiem `sukces` albo `porazka` udaje odpowiedź operatora. Baza pilnuje spójności (`CHECK` na kanał / metodę /
pracownika) i tego, że wypożyczenie i kara mogą być skutecznie opłacone tylko raz (indeksy unikalne częściowe).

## Endpointy

Pełna, interaktywna lista z przykładami: <http://localhost:8000/docs>.

**Publiczne:** `GET /filmy`, `GET /filmy/{id}`, `GET /filmy/{id}/oceny`, `GET /gatunki`, `GET /formaty`, `GET /health`,
`POST /auth/rejestracja`, `POST /auth/login`

**Zalogowany użytkownik:** `GET /auth/ja`

**Klient:** `POST /wypozyczenia`, `GET /wypozyczenia/moje`, `POST /wypozyczenia/{id}/anuluj`,
`POST /platnosci/online`, `POST /platnosci/{id}/symuluj`,
`POST /rezerwacje`, `GET /rezerwacje/moje`, `DELETE /rezerwacje/{id}`,
`GET /adresy/moje`, `POST /adresy`, `PUT/DELETE /adresy/{id}`, `GET /kary/moje`, `PUT/DELETE /filmy/{id}/ocena`

**Pracownik:**
* operacje: `GET /wypozyczenia`, `PATCH /wypozyczenia/{id}/status`, `POST /wypozyczenia/{id}/anuluj`,
  `POST /wypozyczenia/{id}/zwrot`, `POST /wypozyczenia/zwrot-po-numerze`, `POST /platnosci`, `GET /platnosci/sprzedaz`
* zadania automatyczne (ręczne uruchomienie): `POST /admin/nalicz-kary`, `POST /admin/anuluj-przeterminowane`,
  `POST /admin/wygas-rezerwacje`
* widoki: `GET /pracownik/do-przygotowania`, `/do-wyslania`, `/do-odbioru`, `/zalegle`, `/kolejka/{id_film}`,
  `/wypozyczenia/po-numerze/{numer}`
* katalog (`/admin/...`): CRUD dla `filmy`, `nosniki`, `osoby`, `gatunki`, `dystrybutorzy`, `formaty` (cennik)

Usuwanie jest **miękkie** (`is_active = false`), bo rekordy są powiązane z historią wypożyczeń.

## Reguły biznesowe w kodzie

* jedno wypożyczenie trwa maksymalnie 7 dni, a klient może mieć naraz najwyżej 5 niezakończonych wypożyczeń
  (liczą się też zamówienia czekające na płatność lub odbiór; anulowane nie),
* klient z nieopłaconą karą nie wypożyczy (ścieżka 4a); kara jest płatna dopiero po zwrocie (wtedy kwota jest ostateczna) –
  online z panelu klienta albo u pracownika,
* cena za dobę jest zamrażana w wypożyczeniu – zmiana cennika nie zmienia kosztu już złożonych zamówień;
  kara jest liczona według **aktualnej** stawki kary formatu,
* koszt dostawy kurierem jest doliczany do zamówienia (`KOSZT_DOSTAWY_KURIER`), przy odbiorze w punkcie wynosi 0,
* płatność zawsze na pełną kwotę wyliczoną przez system: kurier – online z góry albo za pobraniem, punkt – na miejscu
  przy odbiorze (szczegóły w sekcji [Płatności](#płatności)),
* termin zwrotu liczy się od wydania nośnika; zamówienie można anulować do wysyłki / wydania,
* filmu usuniętego z katalogu nie można wypożyczyć ani zarezerwować; jego aktywne rezerwacje są anulowane,
  a egzemplarze przydzielone z kolejki wracają do puli,
* nośnik przydzielony z rezerwacji może wypożyczyć tylko rezerwujący, w ciągu 24 h; klient widzi w swoich rezerwacjach
  termin i stan techniczny egzemplarza (uwaga, gdy ma ślady użytkowania); uszkodzony nośnik nie trafia do kolejki,
* nowy lub naprawiony nośnik jest od razu przydzielany osobie z kolejki,
* oceniać można tylko film wypożyczony i zwrócony; jedna ocena na film (upsert),
* konta pracowników zakłada administrator w bazie – rejestracja przez API zawsze daje rolę `klient`.

## Struktura projektu

```
docker-compose.yml             PostgreSQL 16 z automatycznym schematem i seedem
db/
  schema.sql                   tabele, indeksy (w tym pg_trgm), triggery updated_at, widoki, procedura sp_nalicz_kary
  seed.sql                     dane testowe (konta, filmy, nośniki, wypożyczenia, kary)
backend/
  .env.example                 wzór konfiguracji
  requirements.txt             zależności aplikacji
  requirements-dev.txt         + zależności do testów
  app/
    main.py                    aplikacja FastAPI, obsługa błędów bazy, harmonogram
    config.py, db.py           konfiguracja (.env) i sesja bazy (transakcja na żądanie)
    security.py, auth.py       JWT, hasła (argon2id), role, logowanie i rejestracja
    katalog.py                 T1 – wyszukiwanie i karta filmu
    wypozyczenia.py            T2, T4 – zamówienia, obieg statusów, anulowanie, zwroty
    rezerwacje.py, kolejka.py  T3 – kolejka rezerwacji i przydział nośników
    kary.py                    T5 – naliczanie kar
    zadania.py                 anulowanie nieopłaconych / nieodebranych zamówień, wygasanie rezerwacji
    scheduler.py               harmonogram zadań automatycznych
    platnosci.py               płatności na miejscu i online (atrapa bramki)
    oceny.py, adresy.py
    admin.py, pracownik.py     panel pracownika: CRUD katalogu i widoki operacyjne
    static/index.html          interfejs demonstracyjny
  tests/                       testy integracyjne (pytest)
```
