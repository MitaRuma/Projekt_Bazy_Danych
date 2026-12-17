from decimal import Decimal
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .config import settings
from .db import get_db
from .kolejka import zwolnij_nosnik
from .security import get_current_user, require_klient, require_pracownik

router = APIRouter(prefix="/wypozyczenia", tags=["wypozyczenia"])

# Obieg zamowienia (dozwolone przejscia ustawiane przez pracownika):
#   kurier: [oczekuje_na_platnosc ->] w_przygotowaniu -> wyslano -> dostarczono
#   punkt:  w_przygotowaniu -> gotowe_do_odbioru -> odebrano
# 'oczekuje_na_platnosc' -> 'w_przygotowaniu' zmienia wylacznie skuteczna platnosc online,
# 'zwrocono' wylacznie T4 (zwrot), 'anulowane' wylacznie anulowanie (klient / pracownik / system).
PRZEJSCIA = {
    "kurier": {"wyslano": "w_przygotowaniu", "dostarczono": "wyslano"},
    "punkt": {"gotowe_do_odbioru": "w_przygotowaniu", "odebrano": "gotowe_do_odbioru"},
}
WYDANE = ("dostarczono", "odebrano")                                   # nosnik jest u klienta
MOZNA_ANULOWAC = ("oczekuje_na_platnosc", "w_przygotowaniu", "gotowe_do_odbioru")
NIEAKTYWNE = ("zwrocono", "anulowane")


class NoweWypozyczenie(BaseModel):
    id_film: int = Field(gt=0)
    id_format: int = Field(gt=0)
    liczba_dni: int = Field(gt=0, le=settings.max_dni_wypozyczenia)
    sposob_odbioru: Literal["punkt", "kurier"]
    # kurier: 'online' (platnosc z gory) albo 'przy_odbiorze' (pobranie u kuriera);
    # punkt: zawsze 'na_miejscu' (mozna pominac)
    sposob_platnosci: Optional[Literal["online", "przy_odbiorze", "na_miejscu"]] = None
    id_adres: Optional[int] = Field(default=None, gt=0)

    @model_validator(mode="after")
    def spojnosc_odbioru_i_platnosci(self):
        if self.sposob_odbioru == "kurier":
            if self.id_adres is None:
                raise ValueError("Przy dostawie kurierem wymagany jest id_adres")
            if self.sposob_platnosci not in ("online", "przy_odbiorze"):
                raise ValueError("Przy dostawie kurierem wybierz sposob_platnosci: 'online' albo 'przy_odbiorze'")
        else:
            if self.id_adres is not None:
                raise ValueError("Przy odbiorze w punkcie nie podaje sie adresu")
            if self.sposob_platnosci not in (None, "na_miejscu"):
                raise ValueError("Przy odbiorze w punkcie platnosc jest na miejscu")
            self.sposob_platnosci = "na_miejscu"
        return self


def _naleznosc_oplacona(db: Session, id_wypozyczenie: int) -> bool:
    return db.execute(text("""SELECT 1 FROM platnosc WHERE id_wypozyczenie = :w AND status = 'zrealizowana'"""),
                      {"w": id_wypozyczenie}).first() is not None


# T2: zlozenie zamowienia. Cala funkcja to JEDNA transakcja (get_db):
# jesli ktorykolwiek krok sie nie uda, rollback cofa wszystkie zmiany.
@router.post("", status_code=status.HTTP_201_CREATED)
def zloz_zamowienie(dane: NoweWypozyczenie, user: dict = Depends(require_klient),
                    db: Session = Depends(get_db, scope="function")):
    id_uzytkownik = user["id_uzytkownik"]

    # 0. film musi byc w katalogu - film usuniety (is_active = false) nie jest wypozyczany
    if db.execute(text("SELECT 1 FROM film WHERE id_film = :f AND is_active"),
                  {"f": dane.id_film}).first() is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Nie ma takiego filmu")

    # 1. adres musi nalezec do tego klienta (walidacja WF.02.1)
    if dane.id_adres is not None:
        adres = db.execute(text(
            "SELECT 1 FROM adres WHERE id_adres = :a AND id_uzytkownik = :u AND is_active"),
            {"a": dane.id_adres, "u": id_uzytkownik}).first()
        if adres is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Nie znaleziono takiego adresu na Twoim koncie")

    # 2. blokada wiersza klienta: rownolegle zamowienia tego samego klienta ustawiaja sie
    #    w kolejke, wiec nie da sie obejsc limitu aktywnych wypozyczen
    db.execute(text("SELECT 1 FROM uzytkownik WHERE id_uzytkownik = :u FOR UPDATE"), {"u": id_uzytkownik})

    # 3. nieoplacone kary blokuja wypozyczenie (sciezka 4a)
    zalegle = db.execute(text("""
        SELECT COALESCE(SUM(k.kwota), 0)
        FROM kara k JOIN wypozyczenie w ON w.id_wypozyczenie = k.id_wypozyczenie
        WHERE w.id_uzytkownik = :u AND k.status = 'naliczona'"""),
        {"u": id_uzytkownik}).scalar_one()
    if zalegle > 0:
        raise HTTPException(status.HTTP_409_CONFLICT,
                            f"Masz nieoplacone kary na kwote {zalegle} zl. Oplac je, aby wypozyczyc film.")

    # 4. limit jednoczesnych wypozyczen (licza sie wszystkie niezakonczone, takze czekajace na platnosc)
    aktywne = db.execute(text("""SELECT COUNT(*) FROM wypozyczenie
                                 WHERE id_uzytkownik = :u AND status NOT IN ('zwrocono', 'anulowane')"""),
                         {"u": id_uzytkownik}).scalar_one()
    if aktywne >= settings.max_aktywnych_wypozyczen:
        raise HTTPException(status.HTTP_409_CONFLICT,
                            f"Masz juz {aktywne} aktywnych wypozyczen (limit: {settings.max_aktywnych_wypozyczen}). "
                            "Zwroc ktorys film, aby wypozyczyc kolejny.")

    # 5. wybor egzemplarza z blokada wiersza. Pierwszenstwo ma egzemplarz
    #    przydzielony temu klientowi z rezerwacji. SKIP LOCKED: gdy inny klient
    #    wlasnie bierze ten sam egzemplarz, pomijamy go zamiast czekac.
    nosnik = db.execute(text("""
        SELECT n.id_nosnik, fo.cena_za_dobe
        FROM nosnik n
        JOIN format fo ON fo.id_format = n.id_format
        JOIN film f    ON f.id_film = n.id_film AND f.is_active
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
    # platnosc online z gory: zamowienie czeka na wplate, dopiero potem trafia do przygotowania
    status_poczatkowy = "oczekuje_na_platnosc" if dane.sposob_platnosci == "online" else "w_przygotowaniu"

    # 6. zapis wypozyczenia z cena zamrozona w momencie zamowienia; data wypozyczenia
    #    i termin zwrotu zostana ustawione przy wydaniu nosnika (termin liczony od wydania)
    try:
        w = db.execute(text("""
            INSERT INTO wypozyczenie (id_uzytkownik, id_nosnik, id_adres, sposob_odbioru, sposob_platnosci,
                   liczba_dni, status, cena_za_dobe, koszt_wypozyczenia, koszt_dostawy)
            VALUES (:u, :n, :adres, :sposob, :platnosc, :dni, :status,
                    :cena, :cena * CAST(:dni AS int), :dostawa)
            RETURNING id_wypozyczenie, koszt_wypozyczenia, koszt_dostawy, created_at"""),
            {"u": id_uzytkownik, "n": nosnik["id_nosnik"], "adres": dane.id_adres,
             "sposob": dane.sposob_odbioru, "platnosc": dane.sposob_platnosci, "dni": dane.liczba_dni,
             "status": status_poczatkowy, "cena": cena, "dostawa": koszt_dostawy}).mappings().one()
    except IntegrityError:
        raise HTTPException(status.HTTP_409_CONFLICT, "Egzemplarz zostal wlasnie wypozyczony. Sprobuj ponownie.")

    # 7. nosnik wypozyczony, rezerwacja (jesli byla) zrealizowana
    db.execute(text("UPDATE nosnik SET status = 'wypozyczony' WHERE id_nosnik = :n"),
               {"n": nosnik["id_nosnik"]})
    db.execute(text("""UPDATE rezerwacja SET status = 'zrealizowana'
                       WHERE id_nosnik = :n AND id_uzytkownik = :u AND status = 'przydzielona'"""),
               {"n": nosnik["id_nosnik"], "u": id_uzytkownik})

    odp = {"id_wypozyczenie": w["id_wypozyczenie"], "status": status_poczatkowy,
           "sposob_odbioru": dane.sposob_odbioru, "sposob_platnosci": dane.sposob_platnosci,
           "cena_za_dobe": cena, "liczba_dni": dane.liczba_dni,
           "koszt_wypozyczenia": w["koszt_wypozyczenia"], "koszt_dostawy": w["koszt_dostawy"],
           "do_zaplaty": w["koszt_wypozyczenia"] + w["koszt_dostawy"]}
    if status_poczatkowy == "oczekuje_na_platnosc":
        odp["oplac_do_minut"] = settings.platnosc_online_minuty
        odp["informacja"] = (f"Oplac zamowienie w ciagu {settings.platnosc_online_minuty} min "
                             "(POST /platnosci/online), inaczej zostanie anulowane.")
    return odp


# lista dla pracownika: zamowienia w toku na gorze, potem zakonczone
@router.get("")
def wszystkie_wypozyczenia(_: dict = Depends(require_pracownik), db: Session = Depends(get_db, scope="function")):
    rows = db.execute(text("""
        SELECT w.id_wypozyczenie, o.imie || ' ' || o.nazwisko AS klient, f.tytul, fo.nazwa AS format,
               w.sposob_odbioru, w.sposob_platnosci, w.status, w.liczba_dni,
               w.data_wypozyczenia, w.termin_zwrotu, w.data_zwrotu,
               w.koszt_wypozyczenia + w.koszt_dostawy AS do_zaplaty,
               EXISTS (SELECT 1 FROM platnosc p WHERE p.id_wypozyczenie = w.id_wypozyczenie
                         AND p.status = 'zrealizowana') AS oplacone,
               k.id_kara, k.kwota AS kara_kwota, k.status AS kara_status
        FROM wypozyczenie w
        JOIN uzytkownik u ON u.id_uzytkownik = w.id_uzytkownik
        JOIN osoba o ON o.id_osoba = u.id_osoba
        JOIN nosnik n ON n.id_nosnik = w.id_nosnik
        JOIN film f ON f.id_film = n.id_film
        JOIN format fo ON fo.id_format = n.id_format
        LEFT JOIN kara k ON k.id_wypozyczenie = w.id_wypozyczenie
        ORDER BY (w.status IN ('zwrocono', 'anulowane')), w.id_wypozyczenie DESC
        LIMIT 100""")).mappings().all()
    return [dict(r) for r in rows]


@router.get("/moje")
def moje_wypozyczenia(user: dict = Depends(require_klient), db: Session = Depends(get_db, scope="function")):
    rows = db.execute(text("""
        SELECT w.id_wypozyczenie, f.tytul, fo.nazwa AS format, w.sposob_odbioru, w.sposob_platnosci,
               w.status, w.liczba_dni, w.created_at AS data_zamowienia,
               w.data_wypozyczenia, w.termin_zwrotu, w.data_zwrotu,
               w.koszt_wypozyczenia, w.koszt_dostawy,
               EXISTS (SELECT 1 FROM platnosc p WHERE p.id_wypozyczenie = w.id_wypozyczenie
                         AND p.status = 'zrealizowana') AS oplacone,
               (w.status IN ('oczekuje_na_platnosc', 'w_przygotowaniu', 'gotowe_do_odbioru')) AS mozna_anulowac
        FROM wypozyczenie w
        JOIN nosnik n ON n.id_nosnik = w.id_nosnik
        JOIN film f ON f.id_film = n.id_film
        JOIN format fo ON fo.id_format = n.id_format
        WHERE w.id_uzytkownik = :u
        ORDER BY w.created_at DESC, w.id_wypozyczenie DESC"""),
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
        WHERE id_wypozyczenie = :w AND status IN ('dostarczono', 'odebrano')
        RETURNING id_nosnik, termin_zwrotu, data_zwrotu"""), {"w": id_wypozyczenie}).mappings().first()
    if w is None:
        istnieje = db.execute(text("SELECT status FROM wypozyczenie WHERE id_wypozyczenie = :w"),
                              {"w": id_wypozyczenie}).scalar()
        if istnieje is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Nie znaleziono wypozyczenia")
        raise HTTPException(status.HTTP_409_CONFLICT,
                            "Zwrot jest mozliwy tylko dla nosnika wydanego klientowi "
                            f"(status 'dostarczono' lub 'odebrano'; aktualnie: '{istnieje}')")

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
    status: Literal["wyslano", "dostarczono", "gotowe_do_odbioru", "odebrano"]
    # tylko przy 'odebrano', gdy klient placi w punkcie w chwili odbioru
    metoda_platnosci: Optional[Literal["gotowka", "karta"]] = None


@router.patch("/{id_wypozyczenie}/status")
def zmien_status(id_wypozyczenie: int, dane: ZmianaStatusu, pracownik: dict = Depends(require_pracownik),
                 db: Session = Depends(get_db, scope="function")):
    """Kolejny krok obiegu zamowienia (pracownik).

    * kurier: `w_przygotowaniu` -> `wyslano` -> `dostarczono` (przy pobraniu wplata jest rejestrowana automatycznie)
    * punkt: `w_przygotowaniu` -> `gotowe_do_odbioru` -> `odebrano` (wymaga oplaty; podaj `metoda_platnosci`,
      jesli klient placi przy odbiorze)

    Przy wydaniu nosnika (`dostarczono` / `odebrano`) ustawiana jest data wypozyczenia i termin zwrotu."""
    w = db.execute(text("""SELECT status, sposob_odbioru, sposob_platnosci, liczba_dni,
                                  koszt_wypozyczenia + koszt_dostawy AS naleznosc
                           FROM wypozyczenie WHERE id_wypozyczenie = :w FOR UPDATE"""),
                   {"w": id_wypozyczenie}).mappings().first()
    if w is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Nie znaleziono wypozyczenia")
    wymagany = PRZEJSCIA[w["sposob_odbioru"]].get(dane.status)
    if wymagany is None or w["status"] != wymagany:
        raise HTTPException(status.HTTP_409_CONFLICT,
                            f"Niedozwolona zmiana: wypozyczenie ({w['sposob_odbioru']}) ma status '{w['status']}', "
                            f"a nie mozna z niego przejsc na '{dane.status}'")
    if dane.metoda_platnosci is not None and dane.status != "odebrano":
        raise HTTPException(422,
                            "metoda_platnosci podaje sie tylko przy odbiorze w punkcie ('odebrano')")

    platnosc = None
    if dane.status in WYDANE and not _naleznosc_oplacona(db, id_wypozyczenie):
        if w["sposob_platnosci"] == "przy_odbiorze":
            metoda = "przy_odbiorze"          # pobranie: kurier pobral naleznosc przy doreczeniu
        elif dane.metoda_platnosci is not None:
            metoda = dane.metoda_platnosci    # punkt: klient placi przy odbiorze
        else:
            raise HTTPException(422,
                                f"Zamowienie nie jest oplacone ({w['naleznosc']} zl). Przy wydaniu podaj "
                                "metoda_platnosci ('gotowka' albo 'karta') albo najpierw zarejestruj platnosc.")
        platnosc = dict(db.execute(text("""
            INSERT INTO platnosc (id_wypozyczenie, id_pracownik, kanal, metoda, kwota, status)
            VALUES (:w, :p, 'na_miejscu', :m, :kwota, 'zrealizowana')
            RETURNING id_platnosc, kanal, metoda, kwota"""),
            {"w": id_wypozyczenie, "p": pracownik["id_uzytkownik"], "m": metoda,
             "kwota": w["naleznosc"]}).mappings().one())

    # wydanie nosnika: od dzisiaj liczy sie czas wypozyczenia
    daty = ", data_wypozyczenia = CURRENT_DATE, termin_zwrotu = CURRENT_DATE + liczba_dni" \
        if dane.status in WYDANE else ""
    row = db.execute(text(f"""UPDATE wypozyczenie SET status = :s{daty}
                              WHERE id_wypozyczenie = :w
                              RETURNING id_wypozyczenie, status, sposob_odbioru,
                                        data_wypozyczenia, termin_zwrotu"""),
                     {"s": dane.status, "w": id_wypozyczenie}).mappings().one()
    return {**row, "platnosc": platnosc}


def anuluj_wypozyczenie(db: Session, id_wypozyczenie: int) -> dict:
    """Anulowanie zamowienia przed wydaniem nosnika (wspolne dla klienta, pracownika i systemu).
    Nosnik wraca do kolejki albo do puli, oczekujaca platnosc online przepada,
    a skuteczna platnosc online jest zwracana klientowi. Wiersz musi byc zablokowany (FOR UPDATE)."""
    w = db.execute(text("""UPDATE wypozyczenie SET status = 'anulowane'
                           WHERE id_wypozyczenie = :w AND status IN
                                 ('oczekuje_na_platnosc', 'w_przygotowaniu', 'gotowe_do_odbioru')
                           RETURNING id_nosnik"""), {"w": id_wypozyczenie}).mappings().one()
    db.execute(text("""UPDATE platnosc SET status = 'nieudana'
                       WHERE id_wypozyczenie = :w AND status = 'oczekujaca'"""), {"w": id_wypozyczenie})
    zwrot = db.execute(text("""UPDATE platnosc SET status = 'zwrocona'
                               WHERE id_wypozyczenie = :w AND status = 'zrealizowana' AND kanal = 'online'
                               RETURNING kwota"""), {"w": id_wypozyczenie}).scalar()
    id_rez = zwolnij_nosnik(db, w["id_nosnik"])
    return {"id_wypozyczenie": id_wypozyczenie, "status": "anulowane",
            "zwrot_platnosci": zwrot, "nosnik_przekazany_rezerwacji": id_rez}


@router.post("/{id_wypozyczenie}/anuluj")
def anuluj(id_wypozyczenie: int, user: dict = Depends(get_current_user),
           db: Session = Depends(get_db, scope="function")):
    """Anulowanie zamowienia, dopoki nosnik nie zostal wyslany ani wydany.
    Klient moze anulowac tylko wlasne zamowienie, pracownik - kazde.
    Zamowienie oplacone online jest zwracane (platnosc 'zwrocona')."""
    w = db.execute(text("""SELECT id_uzytkownik, status FROM wypozyczenie
                           WHERE id_wypozyczenie = :w FOR UPDATE"""), {"w": id_wypozyczenie}).mappings().first()
    if w is None or (user["rola"] == "klient" and w["id_uzytkownik"] != user["id_uzytkownik"]):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Nie znaleziono wypozyczenia")  # cudze tez 404
    if w["status"] not in MOZNA_ANULOWAC:
        raise HTTPException(status.HTTP_409_CONFLICT,
                            f"Zamowienia o statusie '{w['status']}' nie mozna anulowac "
                            "(mozliwe tylko przed wyslaniem lub wydaniem nosnika)")
    return anuluj_wypozyczenie(db, id_wypozyczenie)


class ZwrotPoNumerze(Zwrot):
    numer_inwentarzowy: str = Field(min_length=1, max_length=50)


# T4 (wariant z przypadku uzycia 6.3): pracownik wpisuje numer inwentarzowy nosnika
@router.post("/zwrot-po-numerze")
def zwrot_po_numerze(dane: ZwrotPoNumerze, pracownik: dict = Depends(require_pracownik),
                     db: Session = Depends(get_db, scope="function")):
    id_w = db.execute(text("""
        SELECT w.id_wypozyczenie FROM wypozyczenie w JOIN nosnik n ON n.id_nosnik = w.id_nosnik
        WHERE n.numer_inwentarzowy = :nr AND w.status IN ('dostarczono', 'odebrano')"""),
        {"nr": dane.numer_inwentarzowy}).scalar()
    if id_w is None:  # sciezka alternatywna 2a
        raise HTTPException(status.HTTP_404_NOT_FOUND,
                            "Brak wypozyczenia wydanego klientowi dla tego numeru inwentarzowego")
    return zwrot_nosnika(id_w, Zwrot(stan_techniczny=dane.stan_techniczny), pracownik, db)
