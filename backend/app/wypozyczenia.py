from decimal import Decimal
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .config import settings
from .db import get_db
from .security import require_klient

router = APIRouter(prefix="/wypozyczenia", tags=["wypozyczenia"])


class NoweWypozyczenie(BaseModel):
    id_film: int = Field(gt=0)
    id_format: int = Field(gt=0)
    liczba_dni: int = Field(gt=0, le=settings.max_dni_wypozyczenia)
    sposob_odbioru: Literal["punkt", "kurier"]
    id_adres: Optional[int] = Field(default=None, gt=0)

    @model_validator(mode="after")
    def adres_wymagany_przy_kurierze(self):
        if self.sposob_odbioru == "kurier" and self.id_adres is None:
            raise ValueError("Przy dostawie kurierem wymagany jest id_adres")
        if self.sposob_odbioru == "punkt" and self.id_adres is not None:
            raise ValueError("Przy odbiorze w punkcie nie podaje sie adresu")
        return self


# T2: zlozenie zamowienia. Cala funkcja to JEDNA transakcja (get_db):
# jesli ktorykolwiek krok sie nie uda, rollback cofa wszystkie zmiany.
@router.post("", status_code=status.HTTP_201_CREATED)
def zloz_zamowienie(dane: NoweWypozyczenie, user: dict = Depends(require_klient),
                    db: Session = Depends(get_db)):
    id_uzytkownik = user["id_uzytkownik"]

    # 1. adres musi nalezec do tego klienta (walidacja WF.02.1)
    if dane.id_adres is not None:
        adres = db.execute(text(
            "SELECT 1 FROM adres WHERE id_adres = :a AND id_uzytkownik = :u AND is_active"),
            {"a": dane.id_adres, "u": id_uzytkownik}).first()
        if adres is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Nie znaleziono takiego adresu na Twoim koncie")

    # 2. nieoplacone kary blokuja wypozyczenie (sciezka 4a)
    zalegle = db.execute(text("""
        SELECT COALESCE(SUM(k.kwota), 0)
        FROM kara k JOIN wypozyczenie w ON w.id_wypozyczenie = k.id_wypozyczenie
        WHERE w.id_uzytkownik = :u AND k.status = 'naliczona'"""),
        {"u": id_uzytkownik}).scalar_one()
    if zalegle > 0:
        raise HTTPException(status.HTTP_409_CONFLICT,
                            f"Masz nieoplacone kary na kwote {zalegle} zl. Oplac je, aby wypozyczyc film.")

    # 3. wybor egzemplarza z blokada wiersza. Pierwszenstwo ma egzemplarz
    #    przydzielony temu klientowi z rezerwacji. SKIP LOCKED: gdy inny klient
    #    wlasnie bierze ten sam egzemplarz, pomijamy go zamiast czekac.
    nosnik = db.execute(text("""
        SELECT n.id_nosnik, fo.cena_za_dobe
        FROM nosnik n JOIN format fo ON fo.id_format = n.id_format
        WHERE n.id_film = :id_film AND n.id_format = :id_format
          AND n.is_active AND n.stan_techniczny <> 'uszkodzony'
          AND (n.status = 'dostepny' OR n.id_nosnik IN (
                SELECT id_nosnik FROM rezerwacja
                WHERE id_uzytkownik = :u AND status = 'przydzielona'))
        ORDER BY (n.status = 'zarezerwowany') DESC, n.id_nosnik
        LIMIT 1
        FOR UPDATE OF n SKIP LOCKED"""),
        {"id_film": dane.id_film, "id_format": dane.id_format, "u": id_uzytkownik}).mappings().first()
    if nosnik is None:
        raise HTTPException(status.HTTP_409_CONFLICT,
                            "Brak wolnego egzemplarza w wybranym formacie. Mozesz zapisac sie do kolejki rezerwacji.")

    cena = nosnik["cena_za_dobe"]
    koszt_dostawy = Decimal(str(settings.koszt_dostawy_kurier)) if dane.sposob_odbioru == "kurier" else Decimal(0)

    # 4. zapis wypozyczenia z cena zamrozona w momencie zamowienia
    try:
        w = db.execute(text("""
            INSERT INTO wypozyczenie (id_uzytkownik, id_nosnik, id_adres, sposob_odbioru,
                   data_wypozyczenia, termin_zwrotu, status,
                   cena_za_dobe, koszt_wypozyczenia, koszt_dostawy)
            VALUES (:u, :n, :adres, :sposob, CURRENT_DATE, CURRENT_DATE + CAST(:dni AS int),
                    'w_przygotowaniu', :cena, :cena * CAST(:dni AS int), :dostawa)
            RETURNING id_wypozyczenie, data_wypozyczenia, termin_zwrotu,
                      koszt_wypozyczenia, koszt_dostawy"""),
            {"u": id_uzytkownik, "n": nosnik["id_nosnik"], "adres": dane.id_adres,
             "sposob": dane.sposob_odbioru, "dni": dane.liczba_dni, "cena": cena,
             "dostawa": koszt_dostawy}).mappings().one()
    except IntegrityError:
        raise HTTPException(status.HTTP_409_CONFLICT, "Egzemplarz zostal wlasnie wypozyczony. Sprobuj ponownie.")

    # 5. nosnik wypozyczony, rezerwacja (jesli byla) zrealizowana
    db.execute(text("UPDATE nosnik SET status = 'wypozyczony' WHERE id_nosnik = :n"),
               {"n": nosnik["id_nosnik"]})
    db.execute(text("""UPDATE rezerwacja SET status = 'zrealizowana'
                       WHERE id_nosnik = :n AND id_uzytkownik = :u AND status = 'przydzielona'"""),
               {"n": nosnik["id_nosnik"], "u": id_uzytkownik})

    return {**w, "cena_za_dobe": cena, "liczba_dni": dane.liczba_dni,
            "do_zaplaty": w["koszt_wypozyczenia"] + w["koszt_dostawy"], "status": "w_przygotowaniu"}


@router.get("/moje")
def moje_wypozyczenia(user: dict = Depends(require_klient), db: Session = Depends(get_db)):
    rows = db.execute(text("""
        SELECT w.id_wypozyczenie, f.tytul, fo.nazwa AS format, w.sposob_odbioru, w.status,
               w.data_wypozyczenia, w.termin_zwrotu, w.data_zwrotu,
               w.koszt_wypozyczenia, w.koszt_dostawy
        FROM wypozyczenie w
        JOIN nosnik n ON n.id_nosnik = w.id_nosnik
        JOIN film f ON f.id_film = n.id_film
        JOIN format fo ON fo.id_format = n.id_format
        WHERE w.id_uzytkownik = :u
        ORDER BY w.data_wypozyczenia DESC, w.id_wypozyczenie DESC"""),
        {"u": user["id_uzytkownik"]}).mappings().all()
    return [dict(r) for r in rows]
