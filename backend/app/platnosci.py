"""Platnosci: na miejscu (rejestruje pracownik) i online (klient, atrapa bramki platniczej).

Kategorie platnosci:
* typ    - czego dotyczy: 'wypozyczenie' albo 'kara' (kolumna wyliczana w bazie),
* kanal  - 'na_miejscu' (gotowka / karta w punkcie, 'przy_odbiorze' = pobranie u kuriera)
           albo 'online' (BLIK / karta online, bez udzialu pracownika),
* status - 'oczekujaca' -> 'zrealizowana' | 'nieudana' (online), 'zwrocona' (anulowane zamowienie).

Kwote zawsze wylicza system z bazy - nie przyjmujemy jej od klienta - i platnosc jest pelna.
"""
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import text
from sqlalchemy.orm import Session

from .db import get_db
from .security import require_klient, require_pracownik

router = APIRouter(prefix="/platnosci", tags=["platnosci"])


class CelPlatnosci(BaseModel):
    id_wypozyczenie: Optional[int] = Field(default=None, gt=0)
    id_kara: Optional[int] = Field(default=None, gt=0)

    @model_validator(mode="after")
    def dokladnie_jedno(self):
        if (self.id_wypozyczenie is None) == (self.id_kara is None):
            raise ValueError("Podaj dokladnie jedno z pol: id_wypozyczenie albo id_kara")
        return self


class NowaPlatnosc(CelPlatnosci):
    metoda: Literal["gotowka", "karta", "przy_odbiorze"]


class PlatnoscOnline(CelPlatnosci):
    metoda: Literal["blik", "karta_online"]


def _kara_do_oplaty(db: Session, id_kara: int, id_uzytkownik: Optional[int] = None) -> dict:
    """Wspolne warunki oplaty kary (na miejscu i online). Blokuje wiersz kary."""
    k = db.execute(text("""
        SELECT k.kwota, k.status, w.status AS status_wypozyczenia, w.id_uzytkownik
        FROM kara k JOIN wypozyczenie w ON w.id_wypozyczenie = k.id_wypozyczenie
        WHERE k.id_kara = :k FOR UPDATE OF k"""), {"k": id_kara}).mappings().first()
    if k is None or (id_uzytkownik is not None and k["id_uzytkownik"] != id_uzytkownik):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Nie znaleziono kary")
    if k["status"] != "naliczona":
        raise HTTPException(status.HTTP_409_CONFLICT, f"Kara ma status '{k['status']}' - nie ma czego oplacac")
    if k["status_wypozyczenia"] != "zwrocono":
        raise HTTPException(status.HTTP_409_CONFLICT,
                            "Kare mozna oplacic dopiero po zwrocie nosnika - wtedy jej kwota jest ostateczna")
    if k["kwota"] <= 0:
        raise HTTPException(status.HTTP_409_CONFLICT, "Kara ma kwote 0 - nic do zaplaty")
    return dict(k)


@router.post("", status_code=status.HTTP_201_CREATED)
def rejestruj_platnosc(dane: NowaPlatnosc, pracownik: dict = Depends(require_pracownik),
                       db: Session = Depends(get_db, scope="function")):
    """Wplata na miejscu, rejestrowana przez pracownika.

    * wypozyczenie z odbiorem w punkcie: `gotowka` / `karta` (mozna tez od razu przy `odebrano`),
    * wypozyczenie kurierem za pobraniem: `przy_odbiorze` (rejestrowana tez automatycznie przy `dostarczono`),
    * kara (po zwrocie nosnika): `gotowka` / `karta`.

    Zamowien oplacanych online nie oplaca sie na miejscu."""
    if dane.id_wypozyczenie is not None:
        # blokada wiersza wypozyczenia: dwie rownolegle platnosci tego samego
        # zamowienia ustawia sie w kolejke, wiec druga zobaczy juz wplate
        w = db.execute(text("""
            SELECT status, sposob_platnosci, koszt_wypozyczenia + koszt_dostawy AS naleznosc
            FROM wypozyczenie WHERE id_wypozyczenie = :w FOR UPDATE"""),
            {"w": dane.id_wypozyczenie}).mappings().first()
        if w is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Nie znaleziono wypozyczenia")
        if w["status"] == "anulowane":
            raise HTTPException(status.HTTP_409_CONFLICT, "Zamowienie zostalo anulowane")
        if w["sposob_platnosci"] == "online":
            raise HTTPException(status.HTTP_409_CONFLICT,
                                "To zamowienie klient oplaca online (POST /platnosci/online)")
        if (dane.metoda == "przy_odbiorze") != (w["sposob_platnosci"] == "przy_odbiorze"):
            raise HTTPException(422,
                                "Platnosc 'przy_odbiorze' dotyczy tylko dostawy kurierem za pobraniem "
                                "i jest dla niej jedyna metoda")
        if db.execute(text("SELECT 1 FROM platnosc WHERE id_wypozyczenie = :w AND status = 'zrealizowana'"),
                      {"w": dane.id_wypozyczenie}).first():
            raise HTTPException(status.HTTP_409_CONFLICT, "To wypozyczenie jest juz oplacone")
        kwota = w["naleznosc"]
    else:
        if dane.metoda == "przy_odbiorze":
            raise HTTPException(422, "Kary nie placi sie przy odbiorze")
        kwota = _kara_do_oplaty(db, dane.id_kara)["kwota"]

    p = db.execute(text("""
        INSERT INTO platnosc (id_wypozyczenie, id_kara, id_pracownik, kanal, kwota, metoda, status)
        VALUES (:w, :k, :p, 'na_miejscu', :kwota, :metoda, 'zrealizowana')
        RETURNING id_platnosc, typ, kanal, kwota, metoda, status, data_platnosci"""),
        {"w": dane.id_wypozyczenie, "k": dane.id_kara, "p": pracownik["id_uzytkownik"],
         "kwota": kwota, "metoda": dane.metoda}).mappings().one()
    if dane.id_kara is not None:  # platnosc i zmiana statusu kary w jednej transakcji
        db.execute(text("UPDATE kara SET status = 'oplacona' WHERE id_kara = :k"), {"k": dane.id_kara})
    return {**p, "id_wypozyczenie": dane.id_wypozyczenie, "id_kara": dane.id_kara}


@router.post("/online", status_code=status.HTTP_201_CREATED)
def rozpocznij_platnosc_online(dane: PlatnoscOnline, user: dict = Depends(require_klient),
                               db: Session = Depends(get_db, scope="function")):
    """Klient rozpoczyna platnosc online (BLIK / karta) za wlasne zamowienie kurierem
    oczekujace na platnosc albo za wlasna kare po zwrocie.

    Bramka platnicza jest symulowana: wynik platnosci zglasza `POST /platnosci/{id}/symuluj`
    (w prawdziwym systemie robilaby to bramka operatora). Poprzednia niedokonczona proba przepada."""
    u = user["id_uzytkownik"]
    if dane.id_wypozyczenie is not None:
        w = db.execute(text("""
            SELECT status, sposob_platnosci, koszt_wypozyczenia + koszt_dostawy AS naleznosc
            FROM wypozyczenie WHERE id_wypozyczenie = :w AND id_uzytkownik = :u FOR UPDATE"""),
            {"w": dane.id_wypozyczenie, "u": u}).mappings().first()
        if w is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Nie znaleziono wypozyczenia")
        if w["sposob_platnosci"] != "online":
            raise HTTPException(status.HTTP_409_CONFLICT, "To zamowienie oplaca sie na miejscu, nie online")
        if w["status"] != "oczekuje_na_platnosc":
            raise HTTPException(status.HTTP_409_CONFLICT,
                                f"Zamowienie ma status '{w['status']}' - nie czeka na platnosc")
        kwota = w["naleznosc"]
        cel = "id_wypozyczenie = :w"
    else:
        kwota = _kara_do_oplaty(db, dane.id_kara, u)["kwota"]
        cel = "id_kara = :k"

    db.execute(text(f"UPDATE platnosc SET status = 'nieudana' WHERE {cel} AND status = 'oczekujaca'"),
               {"w": dane.id_wypozyczenie, "k": dane.id_kara})
    p = db.execute(text("""
        INSERT INTO platnosc (id_wypozyczenie, id_kara, id_pracownik, kanal, kwota, metoda, status)
        VALUES (:w, :k, NULL, 'online', :kwota, :metoda, 'oczekujaca')
        RETURNING id_platnosc, typ, kanal, kwota, metoda, status"""),
        {"w": dane.id_wypozyczenie, "k": dane.id_kara, "kwota": kwota, "metoda": dane.metoda}).mappings().one()
    return {**p, "id_wypozyczenie": dane.id_wypozyczenie, "id_kara": dane.id_kara,
            "informacja": f"Symulacja bramki: POST /platnosci/{p['id_platnosc']}/symuluj z wynikiem 'sukces' "
                          "albo 'porazka'"}


class WynikPlatnosci(BaseModel):
    wynik: Literal["sukces", "porazka"]


@router.post("/{id_platnosc}/symuluj")
def symuluj_bramke(id_platnosc: int, dane: WynikPlatnosci, user: dict = Depends(require_klient),
                   db: Session = Depends(get_db, scope="function")):
    """Atrapa powiadomienia z bramki platniczej o wyniku platnosci online.

    Sukces: platnosc `zrealizowana` i - w tej samej transakcji - zamowienie przechodzi do
    `w_przygotowaniu` albo kara do `oplacona`. Porazka: platnosc `nieudana`, mozna sprobowac ponownie,
    dopoki zamowienie nie zostanie anulowane po uplywie czasu na platnosc."""
    cel = db.execute(text("""
        SELECT p.id_wypozyczenie, p.id_kara, COALESCE(w.id_uzytkownik, wk.id_uzytkownik) AS id_uzytkownik
        FROM platnosc p
        LEFT JOIN wypozyczenie w  ON w.id_wypozyczenie = p.id_wypozyczenie
        LEFT JOIN kara k          ON k.id_kara = p.id_kara
        LEFT JOIN wypozyczenie wk ON wk.id_wypozyczenie = k.id_wypozyczenie
        WHERE p.id_platnosc = :p AND p.kanal = 'online'"""), {"p": id_platnosc}).mappings().first()
    if cel is None or cel["id_uzytkownik"] != user["id_uzytkownik"]:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Nie znaleziono platnosci online")

    # blokady w tej samej kolejnosci co przy anulowaniu zamowienia (najpierw wypozyczenie,
    # potem platnosc), zeby rownolegle anulowanie po uplywie czasu nie dalo zakleszczenia
    st_wyp = None
    if cel["id_wypozyczenie"] is not None:
        st_wyp = db.execute(text("SELECT status FROM wypozyczenie WHERE id_wypozyczenie = :w FOR UPDATE"),
                            {"w": cel["id_wypozyczenie"]}).scalar_one()
    st = db.execute(text("SELECT status FROM platnosc WHERE id_platnosc = :p FOR UPDATE"),
                    {"p": id_platnosc}).scalar_one()
    if st != "oczekujaca":   # m.in. zamowienie anulowane po uplywie czasu -> platnosc juz 'nieudana'
        raise HTTPException(status.HTTP_409_CONFLICT, f"Platnosc ma juz status '{st}'")

    if dane.wynik == "porazka":
        db.execute(text("UPDATE platnosc SET status = 'nieudana' WHERE id_platnosc = :p"), {"p": id_platnosc})
        return {"id_platnosc": id_platnosc, "status": "nieudana"}

    if cel["id_wypozyczenie"] is not None:
        if st_wyp != "oczekuje_na_platnosc":
            raise HTTPException(status.HTTP_409_CONFLICT,
                                f"Zamowienie ma status '{st_wyp}' - platnosc nie zostala pobrana")
        db.execute(text("UPDATE wypozyczenie SET status = 'w_przygotowaniu' WHERE id_wypozyczenie = :w"),
                   {"w": cel["id_wypozyczenie"]})
    else:
        oplacona = db.execute(text("""UPDATE kara SET status = 'oplacona'
                                      WHERE id_kara = :k AND status = 'naliczona' RETURNING 1"""),
                              {"k": cel["id_kara"]}).first()
        if oplacona is None:  # kare w miedzyczasie oplacono na miejscu albo umorzono - nie pobieramy drugi raz
            db.execute(text("UPDATE platnosc SET status = 'nieudana' WHERE id_platnosc = :p"), {"p": id_platnosc})
            return {"id_platnosc": id_platnosc, "status": "nieudana",
                    "informacja": "Kara nie wymaga juz zaplaty - platnosc nie zostala pobrana"}
    wynik = db.execute(text("""UPDATE platnosc SET status = 'zrealizowana', data_platnosci = CURRENT_TIMESTAMP
                               WHERE id_platnosc = :p
                               RETURNING id_platnosc, typ, kanal, metoda, kwota, status, data_platnosci"""),
                       {"p": id_platnosc}).mappings().one()
    return dict(wynik)


@router.get("/sprzedaz")
def sprzedaz_miesieczna(_: dict = Depends(require_pracownik), db: Session = Depends(get_db, scope="function")):
    """Zestawienie z widoku v_sprzedaz_miesieczna (miesiac x kanal x metoda; GROUP BY + HAVING)."""
    return [dict(r) for r in db.execute(text("SELECT * FROM v_sprzedaz_miesieczna")).mappings().all()]

