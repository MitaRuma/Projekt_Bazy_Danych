"""Oceny i recenzje filmow (WB.07)."""
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.orm import Session

from .db import get_db
from .security import require_klient

router = APIRouter(tags=["oceny"])


class OcenaIn(BaseModel):
    ocena: int = Field(ge=1, le=5)
    recenzja: Optional[str] = Field(default=None, max_length=1000)


@router.get("/filmy/{id_film}/oceny")
def oceny_filmu(id_film: int, db: Session = Depends(get_db, scope="function")):
    if db.execute(text("SELECT 1 FROM film WHERE id_film = :f AND is_active"), {"f": id_film}).first() is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Nie ma takiego filmu")
    podsumowanie = db.execute(text("""SELECT COUNT(*)::int AS liczba, ROUND(AVG(ocena), 2) AS srednia
                                      FROM ocena WHERE id_film = :f"""), {"f": id_film}).mappings().one()
    oceny = db.execute(text("""SELECT u.login AS autor, o.ocena, o.recenzja, o.updated_at
                               FROM ocena o JOIN uzytkownik u ON u.id_uzytkownik = o.id_uzytkownik
                               WHERE o.id_film = :f ORDER BY o.updated_at DESC"""), {"f": id_film}).mappings().all()
    return {**podsumowanie, "oceny": [dict(r) for r in oceny]}


@router.put("/filmy/{id_film}/ocena")
def wystaw_ocene(id_film: int, d: OcenaIn, user: dict = Depends(require_klient),
                 db: Session = Depends(get_db, scope="function")):
    """Dodaje albo zmienia ocene. Mozna ocenic tylko film, ktory klient wypozyczyl i zwrocil."""
    u = user["id_uzytkownik"]
    if db.execute(text("SELECT 1 FROM film WHERE id_film = :f AND is_active"), {"f": id_film}).first() is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Nie ma takiego filmu")
    obejrzal = db.execute(text("""SELECT 1 FROM wypozyczenie w JOIN nosnik n ON n.id_nosnik = w.id_nosnik
                                  WHERE w.id_uzytkownik = :u AND n.id_film = :f AND w.status = 'zwrocono'
                                  LIMIT 1"""), {"u": u, "f": id_film}).first()
    if obejrzal is None:
        raise HTTPException(status.HTTP_403_FORBIDDEN,
                            "Mozesz ocenic tylko film, ktory wypozyczyles i zwrociles")
    return dict(db.execute(text("""
        INSERT INTO ocena (id_uzytkownik, id_film, ocena, recenzja)
        VALUES (:u, :f, :o, :r)
        ON CONFLICT (id_uzytkownik, id_film) DO UPDATE SET ocena = EXCLUDED.ocena, recenzja = EXCLUDED.recenzja
        RETURNING id_ocena, id_film, ocena, recenzja"""),
        {"u": u, "f": id_film, "o": d.ocena, "r": d.recenzja}).mappings().one())


@router.delete("/filmy/{id_film}/ocena")
def usun_ocene(id_film: int, user: dict = Depends(require_klient),
               db: Session = Depends(get_db, scope="function")):
    n = db.execute(text("DELETE FROM ocena WHERE id_film = :f AND id_uzytkownik = :u"),
                   {"f": id_film, "u": user["id_uzytkownik"]}).rowcount
    if n == 0:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Nie masz oceny tego filmu")
    return {"id_film": id_film, "usunieto": True}
