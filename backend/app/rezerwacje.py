from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .config import settings
from .db import get_db
from .kolejka import zwolnij_nosnik
from .security import require_klient

router = APIRouter(prefix="/rezerwacje", tags=["rezerwacje"])

SQL_POZYCJA = text("""
    SELECT pozycja FROM (
        SELECT id_rezerwacja,
               ROW_NUMBER() OVER (ORDER BY data_rezerwacji, id_rezerwacja) AS pozycja
        FROM rezerwacja WHERE id_film = :f AND status = 'oczekujaca') q
    WHERE id_rezerwacja = :r""")


class NowaRezerwacja(BaseModel):
    id_film: int = Field(gt=0)
    id_format: Optional[int] = Field(default=None, gt=0)  # None = dowolny format


# T3: zapis do kolejki na niedostepny film
@router.post("", status_code=status.HTTP_201_CREATED)
def zapisz_do_kolejki(dane: NowaRezerwacja, user: dict = Depends(require_klient),
                      db: Session = Depends(get_db, scope="function")):
    u = user["id_uzytkownik"]
    if db.execute(text("SELECT 1 FROM film WHERE id_film = :f AND is_active"),
                  {"f": dane.id_film}).first() is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Nie ma takiego filmu")

    if dane.id_format is not None and db.execute(text(
            "SELECT 1 FROM nosnik WHERE id_film = :f AND id_format = :fo AND is_active"),
            {"f": dane.id_film, "fo": dane.id_format}).first() is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Ten film nie jest dostepny w takim formacie")

    # sciezka 3a: klient juz czeka na ten film
    if db.execute(text("""SELECT 1 FROM rezerwacja WHERE id_film = :f AND id_uzytkownik = :u
                          AND status IN ('oczekujaca', 'przydzielona')"""),
                  {"f": dane.id_film, "u": u}).first():
        raise HTTPException(status.HTTP_409_CONFLICT, "Masz juz aktywna rezerwacje na ten film")

    # sciezka 3b: klient ma ten film aktualnie u siebie (niezwrocony egzemplarz)
    if db.execute(text("""SELECT 1 FROM wypozyczenie w
                          JOIN nosnik n ON n.id_nosnik = w.id_nosnik
                          WHERE w.id_uzytkownik = :u AND n.id_film = :f
                            AND w.status NOT IN ('zwrocono', 'anulowane') LIMIT 1"""),
                  {"u": u, "f": dane.id_film}).first():
        raise HTTPException(status.HTTP_409_CONFLICT,
                            "Masz ten film aktualnie wypozyczony - nie mozesz zapisac sie do kolejki")

    # sciezka 3c: zwolnil sie egzemplarz - nie ma sensu stac w kolejce
    if db.execute(text("""SELECT 1 FROM nosnik WHERE id_film = :f AND status = 'dostepny'
                          AND is_active AND stan_techniczny <> 'uszkodzony'
                          AND (CAST(:fo AS int) IS NULL OR id_format = CAST(:fo AS int))"""),
                  {"f": dane.id_film, "fo": dane.id_format}).first():
        raise HTTPException(status.HTTP_409_CONFLICT,
                            "Film jest dostepny - mozesz go od razu wypozyczyc")

    try:
        id_rez = db.execute(text("""
            INSERT INTO rezerwacja (id_uzytkownik, id_film, id_format, status)
            VALUES (:u, :f, :fo, 'oczekujaca') RETURNING id_rezerwacja"""),
            {"u": u, "f": dane.id_film, "fo": dane.id_format}).scalar_one()
    except IntegrityError:  # rownolegle zadanie tego samego klienta (indeks unikalny)
        raise HTTPException(status.HTTP_409_CONFLICT, "Masz juz aktywna rezerwacje na ten film")

    pozycja = db.execute(SQL_POZYCJA, {"f": dane.id_film, "r": id_rez}).scalar_one()
    return {"id_rezerwacja": id_rez, "status": "oczekujaca", "pozycja_w_kolejce": pozycja}


@router.get("/moje")
def moje_rezerwacje(user: dict = Depends(require_klient), db: Session = Depends(get_db, scope="function")):
    """Rezerwacje klienta. Przy przydzielonej: numer i stan techniczny egzemplarza
    (uwaga, gdy ma slady uzytkowania) oraz godzina, o ktorej przydzial wygasa."""
    rows = db.execute(text("""
        SELECT r.id_rezerwacja, f.tytul, fo.nazwa AS format, r.status, r.data_rezerwacji,
               k.pozycja AS pozycja_w_kolejce, n.numer_inwentarzowy AS przydzielony_nosnik,
               r.id_film, n.id_format AS id_format_nosnika, n.stan_techniczny AS stan_nosnika,
               CASE WHEN n.stan_techniczny = 'zadowalajacy'
                    THEN 'Uwaga: egzemplarz ma slady uzytkowania (dziala poprawnie)' END AS uwaga,
               CASE WHEN r.status = 'przydzielona'
                    THEN r.data_przydzielenia + make_interval(hours => :h) END AS wygasa_o
        FROM rezerwacja r
        JOIN film f ON f.id_film = r.id_film
        LEFT JOIN format fo ON fo.id_format = r.id_format
        LEFT JOIN nosnik n ON n.id_nosnik = r.id_nosnik AND r.status = 'przydzielona'
        LEFT JOIN v_kolejka_rezerwacji k ON k.id_rezerwacja = r.id_rezerwacja
        WHERE r.id_uzytkownik = :u
        ORDER BY r.data_rezerwacji DESC"""),
        {"u": user["id_uzytkownik"], "h": settings.rezerwacja_godziny}).mappings().all()
    return [dict(r) for r in rows]


@router.delete("/{id_rezerwacja}")
def anuluj_rezerwacje(id_rezerwacja: int, user: dict = Depends(require_klient),
                      db: Session = Depends(get_db, scope="function")):
    """Anulowanie. Jesli rezerwacja miala juz przydzielony nosnik, ten trafia
    do nastepnej osoby w kolejce albo wraca do puli dostepnych."""
    rez = db.execute(text("""SELECT id_nosnik, status FROM rezerwacja
                             WHERE id_rezerwacja = :r AND id_uzytkownik = :u FOR UPDATE"""),
                     {"r": id_rezerwacja, "u": user["id_uzytkownik"]}).mappings().first()
    if rez is None:  # cudza rezerwacja tez daje 404 - nie zdradzamy, ze istnieje
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Nie znaleziono rezerwacji")
    if rez["status"] not in ("oczekujaca", "przydzielona"):
        raise HTTPException(status.HTTP_409_CONFLICT, f"Rezerwacji o statusie '{rez['status']}' nie mozna anulowac")

    db.execute(text("UPDATE rezerwacja SET status = 'anulowana' WHERE id_rezerwacja = :r"),
               {"r": id_rezerwacja})
    przekazano = None
    if rez["status"] == "przydzielona":
        przekazano = zwolnij_nosnik(db, rez["id_nosnik"])
    return {"id_rezerwacja": id_rezerwacja, "status": "anulowana",
            "nosnik_przekazany_rezerwacji": przekazano}
