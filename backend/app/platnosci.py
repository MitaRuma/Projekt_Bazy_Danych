from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import text
from sqlalchemy.orm import Session

from .db import get_db
from .security import require_pracownik

router = APIRouter(prefix="/platnosci", tags=["platnosci"])


class NowaPlatnosc(BaseModel):
    id_wypozyczenie: Optional[int] = Field(default=None, gt=0)
    id_kara: Optional[int] = Field(default=None, gt=0)
    metoda: Literal["gotowka", "karta", "przy_odbiorze"]

    @model_validator(mode="after")
    def dokladnie_jedno(self):
        if (self.id_wypozyczenie is None) == (self.id_kara is None):
            raise ValueError("Podaj dokladnie jedno z pol: id_wypozyczenie albo id_kara")
        return self


@router.post("", status_code=status.HTTP_201_CREATED)
def rejestruj_platnosc(dane: NowaPlatnosc, pracownik: dict = Depends(require_pracownik),
                       db: Session = Depends(get_db, scope="function")):
    """Pracownik rejestruje wplate. Kwote wylicza system z bazy (nie przyjmujemy
    jej od klienta), a platnosc jest zawsze pelna - nie ma wplat czesciowych."""
    if dane.id_wypozyczenie is not None:
        # blokada wiersza wypozyczenia: dwie rownolegle platnosci tego samego
        # zamowienia ustawia sie w kolejke, wiec druga zobaczy juz wplate
        w = db.execute(text("""
            SELECT sposob_odbioru, koszt_wypozyczenia + koszt_dostawy AS naleznosc
            FROM wypozyczenie WHERE id_wypozyczenie = :w FOR UPDATE"""),
            {"w": dane.id_wypozyczenie}).mappings().first()
        if w is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Nie znaleziono wypozyczenia")
        if dane.metoda == "przy_odbiorze" and w["sposob_odbioru"] != "kurier":
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY,
                                "Platnosc przy odbiorze dotyczy tylko dostawy kurierem")
        if db.execute(text("SELECT 1 FROM platnosc WHERE id_wypozyczenie = :w"),
                      {"w": dane.id_wypozyczenie}).first():
            raise HTTPException(status.HTTP_409_CONFLICT, "To wypozyczenie jest juz oplacone")
        kwota = w["naleznosc"]
    else:
        k = db.execute(text("""
            SELECT k.kwota, k.status, w.status AS status_wypozyczenia
            FROM kara k JOIN wypozyczenie w ON w.id_wypozyczenie = k.id_wypozyczenie
            WHERE k.id_kara = :k FOR UPDATE OF k"""), {"k": dane.id_kara}).mappings().first()
        if k is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Nie znaleziono kary")
        if k["status"] != "naliczona":
            raise HTTPException(status.HTTP_409_CONFLICT, f"Kara ma status '{k['status']}' - nie ma czego oplacac")
        if k["status_wypozyczenia"] != "zwrocono":
            raise HTTPException(status.HTTP_409_CONFLICT,
                                "Kare mozna oplacic dopiero po zwrocie nosnika - wtedy jej kwota jest ostateczna")
        if dane.metoda == "przy_odbiorze":
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Kary nie placi sie przy odbiorze")
        if k["kwota"] <= 0:
            raise HTTPException(status.HTTP_409_CONFLICT, "Kara ma kwote 0 - nic do zaplaty")
        kwota = k["kwota"]

    p = db.execute(text("""
        INSERT INTO platnosc (id_wypozyczenie, id_kara, id_pracownik, kwota, metoda)
        VALUES (:w, :k, :p, :kwota, :metoda)
        RETURNING id_platnosc, kwota, metoda, data_platnosci"""),
        {"w": dane.id_wypozyczenie, "k": dane.id_kara, "p": pracownik["id_uzytkownik"],
         "kwota": kwota, "metoda": dane.metoda}).mappings().one()
    if dane.id_kara is not None:  # platnosc i zmiana statusu kary w jednej transakcji
        db.execute(text("UPDATE kara SET status = 'oplacona' WHERE id_kara = :k"), {"k": dane.id_kara})
    return {**p, "id_wypozyczenie": dane.id_wypozyczenie, "id_kara": dane.id_kara}


@router.get("/sprzedaz")
def sprzedaz_miesieczna(_: dict = Depends(require_pracownik), db: Session = Depends(get_db, scope="function")):
    """Zestawienie z widoku v_sprzedaz_miesieczna (GROUP BY + HAVING)."""
    return [dict(r) for r in db.execute(text("SELECT * FROM v_sprzedaz_miesieczna")).mappings().all()]
