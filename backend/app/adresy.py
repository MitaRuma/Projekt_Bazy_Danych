from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import text
from sqlalchemy.orm import Session

from .db import get_db
from .security import require_klient

router = APIRouter(prefix="/adresy", tags=["adresy"])


def _niepusty(v: str) -> str:
    v = v.strip()
    if not v:
        raise ValueError("Pole nie moze byc puste")
    return v


class AdresIn(BaseModel):
    ulica: str = Field(min_length=1, max_length=150)
    nr_domu: str = Field(min_length=1, max_length=20, pattern=r"^[0-9]+[A-Za-z]?(/[0-9]+[A-Za-z]?)?$")
    kod_pocztowy: str = Field(pattern=r"^[0-9]{2}-[0-9]{3}$")  # WNF.02.1
    miasto: str = Field(min_length=1, max_length=100)
    _t = field_validator("ulica", "miasto")(_niepusty)


@router.get("/moje")
def moje_adresy(user: dict = Depends(require_klient), db: Session = Depends(get_db, scope="function")):
    rows = db.execute(text("""SELECT id_adres, ulica, nr_domu, kod_pocztowy, miasto
                              FROM adres WHERE id_uzytkownik = :u AND is_active ORDER BY id_adres"""),
                      {"u": user["id_uzytkownik"]}).mappings().all()
    return [dict(r) for r in rows]


@router.post("", status_code=status.HTTP_201_CREATED)
def dodaj_adres(d: AdresIn, user: dict = Depends(require_klient),
                db: Session = Depends(get_db, scope="function")):
    return dict(db.execute(text("""
        INSERT INTO adres (id_uzytkownik, ulica, nr_domu, kod_pocztowy, miasto)
        VALUES (:u, :ul, :nr, :kod, :m)
        RETURNING id_adres, ulica, nr_domu, kod_pocztowy, miasto"""),
        {"u": user["id_uzytkownik"], "ul": d.ulica, "nr": d.nr_domu,
         "kod": d.kod_pocztowy, "m": d.miasto}).mappings().one())


@router.put("/{id_adres}")
def edytuj_adres(id_adres: int, d: AdresIn, user: dict = Depends(require_klient),
                 db: Session = Depends(get_db, scope="function")):
    r = db.execute(text("""
        UPDATE adres SET ulica = :ul, nr_domu = :nr, kod_pocztowy = :kod, miasto = :m
        WHERE id_adres = :a AND id_uzytkownik = :u AND is_active
        RETURNING id_adres, ulica, nr_domu, kod_pocztowy, miasto"""),
        {"a": id_adres, "u": user["id_uzytkownik"], "ul": d.ulica, "nr": d.nr_domu,
         "kod": d.kod_pocztowy, "m": d.miasto}).mappings().first()
    if r is None:  # cudzy adres tez daje 404
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Nie znaleziono adresu")
    return dict(r)


@router.delete("/{id_adres}")
def usun_adres(id_adres: int, user: dict = Depends(require_klient),
               db: Session = Depends(get_db, scope="function")):
    """Miekkie usuniecie. Adres uzywany w niezakonczonym wypozyczeniu zostaje."""
    if db.execute(text("""SELECT 1 FROM wypozyczenie WHERE id_adres = :a AND status NOT IN ('zwrocono', 'anulowane') LIMIT 1"""),
                  {"a": id_adres}).first():
        raise HTTPException(status.HTTP_409_CONFLICT, "Adres jest uzywany w aktywnym wypozyczeniu")
    n = db.execute(text("""UPDATE adres SET is_active = false
                           WHERE id_adres = :a AND id_uzytkownik = :u AND is_active"""),
                   {"a": id_adres, "u": user["id_uzytkownik"]}).rowcount
    if n == 0:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Nie znaleziono adresu")
    return {"id_adres": id_adres, "is_active": False}
