from decimal import Decimal
from typing import Literal, Optional  # noqa

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .config import settings
from .db import get_db
from .kolejka import zwolnij_nosnik
from .security import require_klient, require_pracownik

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
                    db: Session = Depends(get_db, scope="function")):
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


# lista dla pracownika: zamowienia w toku na gorze, potem zakonczone
@router.get("")
def wszystkie_wypozyczenia(_: dict = Depends(require_pracownik), db: Session = Depends(get_db, scope="function")):
    rows = db.execute(text("""
        SELECT w.id_wypozyczenie, o.imie || ' ' || o.nazwisko AS klient, f.tytul, fo.nazwa AS format,
               w.sposob_odbioru, w.status, w.termin_zwrotu, w.data_zwrotu,
               w.koszt_wypozyczenia + w.koszt_dostawy AS do_zaplaty,
               EXISTS (SELECT 1 FROM platnosc p WHERE p.id_wypozyczenie = w.id_wypozyczenie) AS oplacone,
               k.id_kara, k.kwota AS kara_kwota, k.status AS kara_status
        FROM wypozyczenie w
        JOIN uzytkownik u ON u.id_uzytkownik = w.id_uzytkownik
        JOIN osoba o ON o.id_osoba = u.id_osoba
        JOIN nosnik n ON n.id_nosnik = w.id_nosnik
        JOIN film f ON f.id_film = n.id_film
        JOIN format fo ON fo.id_format = n.id_format
        LEFT JOIN kara k ON k.id_wypozyczenie = w.id_wypozyczenie
        ORDER BY (w.status = 'zwrocono'), w.id_wypozyczenie DESC
        LIMIT 100""")).mappings().all()
    return [dict(r) for r in rows]


@router.get("/moje")
def moje_wypozyczenia(user: dict = Depends(require_klient), db: Session = Depends(get_db, scope="function")):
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


class Zwrot(BaseModel):
    stan_techniczny: Literal["bardzo_dobry", "dobry", "zadowalajacy", "uszkodzony"]


# T4: zwrot nosnika (pracownik)
@router.post("/{id_wypozyczenie}/zwrot")
def zwrot_nosnika(id_wypozyczenie: int, dane: Zwrot, _: dict = Depends(require_pracownik),
                  db: Session = Depends(get_db, scope="function")):
    # 1. zamkniecie wypozyczenia. Warunek statusu w UPDATE sprawia, ze drugi,
    #    rownolegly lub powtorzony zwrot zmieni 0 wierszy i zostanie odrzucony.
    w = db.execute(text("""
        UPDATE wypozyczenie SET data_zwrotu = CURRENT_DATE, status = 'zwrocono'
        WHERE id_wypozyczenie = :w AND status = 'dostarczono'
        RETURNING id_nosnik, termin_zwrotu, data_zwrotu"""), {"w": id_wypozyczenie}).mappings().first()
    if w is None:
        istnieje = db.execute(text("SELECT status FROM wypozyczenie WHERE id_wypozyczenie = :w"),
                              {"w": id_wypozyczenie}).scalar()
        if istnieje is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Nie znaleziono wypozyczenia")
        raise HTTPException(status.HTTP_409_CONFLICT,
                            f"Zwrot jest mozliwy tylko dla wypozyczen o statusie 'dostarczono' (aktualnie: '{istnieje}')")

    # 2. kara za zwloke: ostateczna kwota nadpisuje te naliczona przez T5,
    #    ale kar oplaconych i umorzonych nie ruszamy
    dni_zwloki = (w["data_zwrotu"] - w["termin_zwrotu"]).days
    kara = None
    if dni_zwloki > 0:
        kara = db.execute(text("""
            INSERT INTO kara (id_wypozyczenie, liczba_dni_zwloki, kwota, status)
            SELECT :w, :dni, :dni * f.stawka_kary_za_dobe, 'naliczona'
            FROM nosnik n JOIN format f ON f.id_format = n.id_format
            WHERE n.id_nosnik = :n
            ON CONFLICT (id_wypozyczenie) DO UPDATE
                SET liczba_dni_zwloki = EXCLUDED.liczba_dni_zwloki, kwota = EXCLUDED.kwota
                WHERE kara.status = 'naliczona'
            RETURNING id_kara, liczba_dni_zwloki, kwota, status"""),
            {"w": id_wypozyczenie, "dni": dni_zwloki, "n": w["id_nosnik"]}).mappings().first()
        if kara is None:  # konflikt, ale kara juz oplacona/umorzona - zostaje bez zmian
            kara = db.execute(text("SELECT id_kara, liczba_dni_zwloki, kwota, status FROM kara "
                                   "WHERE id_wypozyczenie = :w"), {"w": id_wypozyczenie}).mappings().first()

    # 3. nosnik: uszkodzony wypada z obiegu, sprawny idzie do kolejki lub do puli
    id_rez = zwolnij_nosnik(db, w["id_nosnik"], dane.stan_techniczny)
    nosnik_status = db.execute(text("SELECT status FROM nosnik WHERE id_nosnik = :n"),
                               {"n": w["id_nosnik"]}).scalar_one()

    return {"id_wypozyczenie": id_wypozyczenie, "data_zwrotu": w["data_zwrotu"],
            "dni_zwloki": max(dni_zwloki, 0), "kara": dict(kara) if kara else None,
            "status_nosnika": nosnik_status, "przydzielono_rezerwacji": id_rez}


class ZmianaStatusu(BaseModel):
    status: Literal["wyslano", "dostarczono"]


# Obieg zamowienia: kurier  w_przygotowaniu -> wyslano -> dostarczono
#                   punkt   w_przygotowaniu -> dostarczono (wydanie w punkcie)
# Status 'zwrocono' ustawia wylacznie T4 (zwrot), bo wymaga naliczenia kary.
@router.patch("/{id_wypozyczenie}/status")
def zmien_status(id_wypozyczenie: int, dane: ZmianaStatusu, _: dict = Depends(require_pracownik),
                 db: Session = Depends(get_db, scope="function")):
    if dane.status == "wyslano":
        warunek = "status = 'w_przygotowaniu' AND sposob_odbioru = 'kurier'"
    else:
        warunek = ("((status = 'wyslano' AND sposob_odbioru = 'kurier') "
                   "OR (status = 'w_przygotowaniu' AND sposob_odbioru = 'punkt'))")
    row = db.execute(text(f"""UPDATE wypozyczenie SET status = :s
                              WHERE id_wypozyczenie = :w AND {warunek}
                              RETURNING id_wypozyczenie, status, sposob_odbioru"""),
                     {"s": dane.status, "w": id_wypozyczenie}).mappings().first()
    if row is None:
        w = db.execute(text("SELECT status, sposob_odbioru FROM wypozyczenie WHERE id_wypozyczenie = :w"),
                       {"w": id_wypozyczenie}).mappings().first()
        if w is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Nie znaleziono wypozyczenia")
        raise HTTPException(status.HTTP_409_CONFLICT,
                            f"Niedozwolona zmiana: wypozyczenie ({w['sposob_odbioru']}) ma status '{w['status']}', "
                            f"a nie mozna z niego przejsc na '{dane.status}'")
    return dict(row)


class ZwrotPoNumerze(Zwrot):
    numer_inwentarzowy: str = Field(min_length=1, max_length=50)


# T4 (wariant z przypadku uzycia 6.3): pracownik wpisuje numer inwentarzowy nosnika
@router.post("/zwrot-po-numerze")
def zwrot_po_numerze(dane: ZwrotPoNumerze, pracownik: dict = Depends(require_pracownik),
                     db: Session = Depends(get_db, scope="function")):
    id_w = db.execute(text("""
        SELECT w.id_wypozyczenie FROM wypozyczenie w JOIN nosnik n ON n.id_nosnik = w.id_nosnik
        WHERE n.numer_inwentarzowy = :nr AND w.status = 'dostarczono'"""),
        {"nr": dane.numer_inwentarzowy}).scalar()
    if id_w is None:  # sciezka alternatywna 2a
        raise HTTPException(status.HTTP_404_NOT_FOUND,
                            "Brak wypozyczenia (o statusie 'dostarczono') dla tego numeru inwentarzowego")
    return zwrot_nosnika(id_w, Zwrot(stan_techniczny=dane.stan_techniczny), pracownik, db)
