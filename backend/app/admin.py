"""Panel pracownika: zarzadzanie katalogiem (WB.01 / WF.01.1).

Dodawanie, edycja i "usuwanie" filmow, osob, gatunkow, dystrybutorow,
formatow (cennik) oraz fizycznych nosnikow. Usuwanie jest miekkie
(is_active = false), bo rekordy sa powiazane z historia wypozyczen.
Wszystkie endpointy wymagaja roli 'pracownik'.
"""
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy import text
from sqlalchemy.orm import Session

from .db import get_db
from .kolejka import zwolnij_nosnik
from .security import require_pracownik

router = APIRouter(prefix="/admin", tags=["panel pracownika"],
                   dependencies=[Depends(require_pracownik)])

Stan = Literal["bardzo_dobry", "dobry", "zadowalajacy", "uszkodzony"]


def _nie_znaleziono(co: str):
    return HTTPException(status.HTTP_404_NOT_FOUND, f"Nie znaleziono: {co}")


def _tekst(v: str) -> str:
    v = v.strip()
    if not v:
        raise ValueError("Pole nie moze byc puste")
    return v


# Slowniki: gatunek, dystrybutor, osoba

class NazwaIn(BaseModel):
    nazwa: str = Field(min_length=1, max_length=100)
    _t = field_validator("nazwa")(_tekst)


class DystrybutorIn(BaseModel):
    nazwa: str = Field(min_length=1, max_length=200)
    _t = field_validator("nazwa")(_tekst)


class OsobaIn(BaseModel):
    imie: str = Field(min_length=1, max_length=100)
    nazwisko: str = Field(min_length=1, max_length=100)
    _t = field_validator("imie", "nazwisko")(_tekst)


@router.get("/gatunki")
def lista_gatunkow(db: Session = Depends(get_db, scope="function")):
    return [dict(r) for r in db.execute(text(
        "SELECT id_gatunek, nazwa, is_active FROM gatunek ORDER BY nazwa")).mappings().all()]


@router.post("/gatunki", status_code=status.HTTP_201_CREATED)
def dodaj_gatunek(d: NazwaIn, db: Session = Depends(get_db, scope="function")):
    # UNIQUE(nazwa) -> 409 z globalnego handlera IntegrityError
    return dict(db.execute(text(
        "INSERT INTO gatunek (nazwa) VALUES (:n) RETURNING id_gatunek, nazwa"),
        {"n": d.nazwa}).mappings().one())


@router.put("/gatunki/{id_gatunek}")
def edytuj_gatunek(id_gatunek: int, d: NazwaIn, db: Session = Depends(get_db, scope="function")):
    r = db.execute(text("UPDATE gatunek SET nazwa = :n WHERE id_gatunek = :i RETURNING id_gatunek, nazwa"),
                   {"n": d.nazwa, "i": id_gatunek}).mappings().first()
    if r is None:
        raise _nie_znaleziono("gatunek")
    return dict(r)


@router.delete("/gatunki/{id_gatunek}")
def usun_gatunek(id_gatunek: int, db: Session = Depends(get_db, scope="function")):
    n = db.execute(text("UPDATE gatunek SET is_active = false WHERE id_gatunek = :i AND is_active"),
                   {"i": id_gatunek}).rowcount
    if n == 0:
        raise _nie_znaleziono("aktywny gatunek")
    return {"id_gatunek": id_gatunek, "is_active": False}


@router.get("/dystrybutorzy")
def lista_dystrybutorow(db: Session = Depends(get_db, scope="function")):
    return [dict(r) for r in db.execute(text(
        "SELECT id_dystrybutor, nazwa, is_active FROM dystrybutor ORDER BY nazwa")).mappings().all()]


@router.post("/dystrybutorzy", status_code=status.HTTP_201_CREATED)
def dodaj_dystrybutora(d: DystrybutorIn, db: Session = Depends(get_db, scope="function")):
    return dict(db.execute(text(
        "INSERT INTO dystrybutor (nazwa) VALUES (:n) RETURNING id_dystrybutor, nazwa"),
        {"n": d.nazwa}).mappings().one())


@router.put("/dystrybutorzy/{id_dystrybutor}")
def edytuj_dystrybutora(id_dystrybutor: int, d: DystrybutorIn, db: Session = Depends(get_db, scope="function")):
    r = db.execute(text("UPDATE dystrybutor SET nazwa = :n WHERE id_dystrybutor = :i "
                        "RETURNING id_dystrybutor, nazwa"), {"n": d.nazwa, "i": id_dystrybutor}).mappings().first()
    if r is None:
        raise _nie_znaleziono("dystrybutor")
    return dict(r)


@router.delete("/dystrybutorzy/{id_dystrybutor}")
def usun_dystrybutora(id_dystrybutor: int, db: Session = Depends(get_db, scope="function")):
    if db.execute(text("SELECT 1 FROM film WHERE id_dystrybutor = :i AND is_active LIMIT 1"),
                  {"i": id_dystrybutor}).first():
        raise HTTPException(status.HTTP_409_CONFLICT, "Dystrybutor ma aktywne filmy - najpierw je dezaktywuj")
    n = db.execute(text("UPDATE dystrybutor SET is_active = false WHERE id_dystrybutor = :i AND is_active"),
                   {"i": id_dystrybutor}).rowcount
    if n == 0:
        raise _nie_znaleziono("aktywny dystrybutor")
    return {"id_dystrybutor": id_dystrybutor, "is_active": False}


@router.get("/osoby")
def lista_osob(q: Optional[str] = None, limit: int = Query(50, ge=1, le=200),
               db: Session = Depends(get_db, scope="function")):
    """Tworcy filmow (osoby niepowiazane z kontem uzytkownika), opcjonalnie filtr po imieniu/nazwisku."""
    rows = db.execute(text("""
        SELECT o.id_osoba, o.imie, o.nazwisko, o.is_active
        FROM osoba o
        WHERE NOT EXISTS (SELECT 1 FROM uzytkownik u WHERE u.id_osoba = o.id_osoba)
          AND (CAST(:q AS text) IS NULL OR (o.imie || ' ' || o.nazwisko) ILIKE '%' || CAST(:q AS text) || '%')
        ORDER BY o.nazwisko, o.imie LIMIT :lim"""), {"q": q or None, "lim": limit}).mappings().all()
    return [dict(r) for r in rows]


@router.post("/osoby", status_code=status.HTTP_201_CREATED)
def dodaj_osobe(d: OsobaIn, db: Session = Depends(get_db, scope="function")):
    return dict(db.execute(text(
        "INSERT INTO osoba (imie, nazwisko) VALUES (:i, :n) RETURNING id_osoba, imie, nazwisko"),
        {"i": d.imie, "n": d.nazwisko}).mappings().one())


@router.put("/osoby/{id_osoba}")
def edytuj_osobe(id_osoba: int, d: OsobaIn, db: Session = Depends(get_db, scope="function")):
    # osoby powiazane z kontami uzytkownikow edytuje sie innym kanalem, nie tu
    r = db.execute(text("""UPDATE osoba SET imie = :i, nazwisko = :n
                           WHERE id_osoba = :o
                             AND NOT EXISTS (SELECT 1 FROM uzytkownik u WHERE u.id_osoba = osoba.id_osoba)
                           RETURNING id_osoba, imie, nazwisko"""),
                   {"i": d.imie, "n": d.nazwisko, "o": id_osoba}).mappings().first()
    if r is None:
        raise _nie_znaleziono("tworca filmowy")
    return dict(r)


@router.delete("/osoby/{id_osoba}")
def usun_osobe(id_osoba: int, db: Session = Depends(get_db, scope="function")):
    n = db.execute(text("""UPDATE osoba SET is_active = false
                           WHERE id_osoba = :o AND is_active
                             AND NOT EXISTS (SELECT 1 FROM uzytkownik u WHERE u.id_osoba = osoba.id_osoba)"""),
                   {"o": id_osoba}).rowcount
    if n == 0:
        raise _nie_znaleziono("aktywny tworca filmowy")
    return {"id_osoba": id_osoba, "is_active": False}



# Format = cennik (cena za dobe i stawka kary)

class FormatIn(BaseModel):
    nazwa: str = Field(min_length=1, max_length=50)
    cena_za_dobe: float = Field(gt=0, le=10000)
    stawka_kary_za_dobe: float = Field(ge=0, le=10000)
    _t = field_validator("nazwa")(_tekst)


@router.get("/formaty")
def lista_formatow(db: Session = Depends(get_db, scope="function")):
    return [dict(r) for r in db.execute(text(
        """SELECT id_format, nazwa, cena_za_dobe, stawka_kary_za_dobe, is_active
           FROM format ORDER BY id_format""")).mappings().all()]


@router.post("/formaty", status_code=status.HTTP_201_CREATED)
def dodaj_format(d: FormatIn, db: Session = Depends(get_db, scope="function")):
    return dict(db.execute(text("""INSERT INTO format (nazwa, cena_za_dobe, stawka_kary_za_dobe)
                                   VALUES (:n, :c, :k)
                                   RETURNING id_format, nazwa, cena_za_dobe, stawka_kary_za_dobe"""),
                           {"n": d.nazwa, "c": d.cena_za_dobe, "k": d.stawka_kary_za_dobe}).mappings().one())


@router.put("/formaty/{id_format}")
def edytuj_format(id_format: int, d: FormatIn, db: Session = Depends(get_db, scope="function")):
    """Zmiana cennika. Nie wplywa na istniejace wypozyczenia - maja zamrozona cene."""
    r = db.execute(text("""UPDATE format SET nazwa = :n, cena_za_dobe = :c, stawka_kary_za_dobe = :k
                           WHERE id_format = :i
                           RETURNING id_format, nazwa, cena_za_dobe, stawka_kary_za_dobe"""),
                   {"n": d.nazwa, "c": d.cena_za_dobe, "k": d.stawka_kary_za_dobe, "i": id_format}).mappings().first()
    if r is None:
        raise _nie_znaleziono("format")
    return dict(r)


@router.delete("/formaty/{id_format}")
def usun_format(id_format: int, db: Session = Depends(get_db, scope="function")):
    if db.execute(text("SELECT 1 FROM nosnik WHERE id_format = :i AND is_active LIMIT 1"),
                  {"i": id_format}).first():
        raise HTTPException(status.HTTP_409_CONFLICT, "Istnieja aktywne nosniki w tym formacie")
    n = db.execute(text("UPDATE format SET is_active = false WHERE id_format = :i AND is_active"),
                   {"i": id_format}).rowcount
    if n == 0:
        raise _nie_znaleziono("aktywny format")
    return {"id_format": id_format, "is_active": False}



# Filmy

class ObsadaIn(BaseModel):
    id_osoba: int = Field(gt=0)
    rola: Literal["rezyser", "aktor"]


class FilmBase(BaseModel):
    tytul: str = Field(min_length=1, max_length=255)
    opis: Optional[str] = Field(default=None, max_length=5000)
    rok_produkcji: int = Field(ge=1888, le=2100)
    id_dystrybutor: int = Field(gt=0)
    _t = field_validator("tytul")(_tekst)


class FilmIn(FilmBase):
    gatunki: list[int] = Field(min_length=1)
    osoby: list[ObsadaIn] = Field(min_length=1)

    @model_validator(mode="after")
    def spojnosc(self):
        _sprawdz_obsade(self.osoby)
        if len(set(self.gatunki)) != len(self.gatunki):
            raise ValueError("Gatunki nie moga sie powtarzac")
        return self


class FilmUpdate(BaseModel):
    """PATCH: podajesz tylko pola do zmiany; listy gatunki/osoby zastepuja cale zbiory."""
    tytul: Optional[str] = Field(default=None, min_length=1, max_length=255)
    opis: Optional[str] = Field(default=None, max_length=5000)
    rok_produkcji: Optional[int] = Field(default=None, ge=1888, le=2100)
    id_dystrybutor: Optional[int] = Field(default=None, gt=0)
    gatunki: Optional[list[int]] = Field(default=None, min_length=1)
    osoby: Optional[list[ObsadaIn]] = Field(default=None, min_length=1)

    @model_validator(mode="after")
    def spojnosc(self):
        if self.osoby is not None:
            _sprawdz_obsade(self.osoby)
        if self.gatunki is not None and len(set(self.gatunki)) != len(self.gatunki):
            raise ValueError("Gatunki nie moga sie powtarzac")
        return self


def _sprawdz_obsade(osoby: list[ObsadaIn]):
    if not any(o.rola == "rezyser" for o in osoby):
        raise ValueError("Film musi miec co najmniej jednego rezysera")
    if len({(o.id_osoba, o.rola) for o in osoby}) != len(osoby):
        raise ValueError("Ta sama osoba w tej samej roli nie moze wystapic dwa razy")


def _zapisz_powiazania(db: Session, id_film: int, gatunki, osoby):
    """Sprawdza, ze wskazane rekordy istnieja i sa aktywne, po czym podmienia powiazania."""
    if gatunki is not None:
        ile = db.execute(text("SELECT COUNT(*) FROM gatunek WHERE id_gatunek = ANY(:g) AND is_active"),
                         {"g": gatunki}).scalar_one()
        if ile != len(gatunki):
            raise HTTPException(422, "Nieistniejacy lub nieaktywny gatunek")
        db.execute(text("DELETE FROM gatunek_film WHERE id_film = :f"), {"f": id_film})
        for g in gatunki:
            db.execute(text("INSERT INTO gatunek_film (id_film, id_gatunek) VALUES (:f, :g)"),
                       {"f": id_film, "g": g})
    if osoby is not None:
        ids = list({o.id_osoba for o in osoby})
        ile = db.execute(text("SELECT COUNT(*) FROM osoba WHERE id_osoba = ANY(:o) AND is_active"),
                         {"o": ids}).scalar_one()
        if ile != len(ids):
            raise HTTPException(422, "Nieistniejaca lub nieaktywna osoba")
        db.execute(text("DELETE FROM osoba_film WHERE id_film = :f"), {"f": id_film})
        for o in osoby:
            db.execute(text("INSERT INTO osoba_film (id_film, id_osoba, rola) VALUES (:f, :o, :r)"),
                       {"f": id_film, "o": o.id_osoba, "r": o.rola})


def _dystrybutor_aktywny(db: Session, id_dystrybutor: int):
    if db.execute(text("SELECT 1 FROM dystrybutor WHERE id_dystrybutor = :d AND is_active"),
                  {"d": id_dystrybutor}).first() is None:
        raise HTTPException(422, "Nieistniejacy lub nieaktywny dystrybutor")


@router.post("/filmy", status_code=status.HTTP_201_CREATED)
def dodaj_film(d: FilmIn, db: Session = Depends(get_db, scope="function")):
    _dystrybutor_aktywny(db, d.id_dystrybutor)
    id_film = db.execute(text("""INSERT INTO film (tytul, opis, rok_produkcji, id_dystrybutor)
                                 VALUES (:t, :o, :r, :d) RETURNING id_film"""),
                         {"t": d.tytul, "o": d.opis, "r": d.rok_produkcji, "d": d.id_dystrybutor}).scalar_one()
    _zapisz_powiazania(db, id_film, d.gatunki, d.osoby)
    return {"id_film": id_film, "tytul": d.tytul}


@router.patch("/filmy/{id_film}")
def edytuj_film(id_film: int, d: FilmUpdate, db: Session = Depends(get_db, scope="function")):
    if db.execute(text("SELECT 1 FROM film WHERE id_film = :f AND is_active FOR UPDATE"),
                  {"f": id_film}).first() is None:
        raise _nie_znaleziono("aktywny film")
    pola = d.model_dump(exclude_unset=True, exclude={"gatunki", "osoby"})
    if "tytul" in pola and pola["tytul"] is not None:
        pola["tytul"] = pola["tytul"].strip()
        if not pola["tytul"]:
            raise HTTPException(422, "Tytul nie moze byc pusty")
    if any(pola.get(k, 0) is None for k in ("tytul", "rok_produkcji", "id_dystrybutor")):
        raise HTTPException(422, "Pola tytul, rok_produkcji, id_dystrybutor nie moga byc null")
    if "id_dystrybutor" in pola:
        _dystrybutor_aktywny(db, pola["id_dystrybutor"])
    if pola:
        # nazwy kolumn pochodza z modelu Pydantic (staly zbior), wartosci sa parametryzowane
        ustaw = ", ".join(f"{k} = :{k}" for k in pola)
        db.execute(text(f"UPDATE film SET {ustaw} WHERE id_film = :f"), {**pola, "f": id_film})
    _zapisz_powiazania(db, id_film, d.gatunki, d.osoby)
    return {"id_film": id_film, "zmieniono": sorted(set(pola) | ({"gatunki"} if d.gatunki else set())
                                                    | ({"osoby"} if d.osoby else set()))}


@router.delete("/filmy/{id_film}")
def usun_film(id_film: int, db: Session = Depends(get_db, scope="function")):
    """Dezaktywacja filmu: znika z katalogu i nie mozna go juz wypozyczyc.
    Wszystkie aktywne rezerwacje (oczekujace i przydzielone) sa anulowane, a egzemplarze
    przydzielone z kolejki wracaja do puli. Egzemplarze aktualnie wypozyczone wracaja
    normalnie (zwrot dziala dalej)."""
    if db.execute(text("UPDATE film SET is_active = false WHERE id_film = :f AND is_active RETURNING 1"),
                  {"f": id_film}).first() is None:
        raise _nie_znaleziono("aktywny film")
    # najpierw kolejka, zeby zwalniany nosnik nie zostal przydzielony kolejnej osobie
    anulowane = db.execute(text("""UPDATE rezerwacja SET status = 'anulowana'
                                   WHERE id_film = :f AND status = 'oczekujaca'"""), {"f": id_film}).rowcount
    przydzielone = db.execute(text("""UPDATE rezerwacja SET status = 'anulowana'
                                      WHERE id_film = :f AND status = 'przydzielona'
                                      RETURNING id_nosnik"""), {"f": id_film}).scalars().all()
    for id_nosnik in przydzielone:
        zwolnij_nosnik(db, id_nosnik)  # kolejka jest juz pusta -> nosnik wraca do puli
    return {"id_film": id_film, "is_active": False,
            "anulowane_rezerwacje": anulowane + len(przydzielone),
            "zwolnione_nosniki": przydzielone}



# Nosniki (fizyczne egzemplarze)

class NosnikIn(BaseModel):
    id_film: int = Field(gt=0)
    id_format: int = Field(gt=0)
    numer_inwentarzowy: str = Field(min_length=1, max_length=50, pattern=r"^[A-Za-z0-9._-]+$")
    stan_techniczny: Literal["bardzo_dobry", "dobry", "zadowalajacy"] = "bardzo_dobry"


class NosnikUpdate(BaseModel):
    stan_techniczny: Optional[Stan] = None
    status: Optional[Literal["dostepny", "uszkodzony", "wycofany"]] = None

    @model_validator(mode="after")
    def niepuste_i_spojne(self):
        if self.stan_techniczny is None and self.status is None:
            raise ValueError("Podaj stan_techniczny i/lub status")
        if self.status == "dostepny" and self.stan_techniczny == "uszkodzony":
            raise ValueError("Uszkodzony nosnik nie moze byc dostepny")
        return self


@router.get("/nosniki")
def lista_nosnikow(id_film: Optional[int] = None, status_nosnika: Optional[str] = None,
                   db: Session = Depends(get_db, scope="function")):
    rows = db.execute(text("""
        SELECT n.id_nosnik, n.numer_inwentarzowy, f.tytul, fo.nazwa AS format,
               n.stan_techniczny, n.status, n.is_active
        FROM nosnik n JOIN film f ON f.id_film = n.id_film JOIN format fo ON fo.id_format = n.id_format
        WHERE (CAST(:f AS int) IS NULL OR n.id_film = CAST(:f AS int))
          AND (CAST(:s AS text) IS NULL OR n.status = CAST(:s AS text))
        ORDER BY n.id_nosnik"""), {"f": id_film, "s": status_nosnika}).mappings().all()
    return [dict(r) for r in rows]


@router.post("/nosniki", status_code=status.HTTP_201_CREATED)
def dodaj_nosnik(d: NosnikIn, db: Session = Depends(get_db, scope="function")):
    """Nowy egzemplarz. Jesli ktos czeka w kolejce na ten film, dostaje go od razu."""
    if db.execute(text("SELECT 1 FROM film WHERE id_film = :f AND is_active"), {"f": d.id_film}).first() is None:
        raise _nie_znaleziono("aktywny film")
    if db.execute(text("SELECT 1 FROM format WHERE id_format = :f AND is_active"), {"f": d.id_format}).first() is None:
        raise _nie_znaleziono("aktywny format")
    # UNIQUE(numer_inwentarzowy) -> 409 z handlera IntegrityError
    id_nosnik = db.execute(text("""INSERT INTO nosnik (id_film, id_format, numer_inwentarzowy, stan_techniczny, status)
                                   VALUES (:f, :fo, :nr, :st, 'wypozyczony') RETURNING id_nosnik"""),
                           {"f": d.id_film, "fo": d.id_format, "nr": d.numer_inwentarzowy,
                            "st": d.stan_techniczny}).scalar_one()
    # wstawiamy jako 'wypozyczony' i od razu "zwracamy": ta sama logika co przy zwrocie
    # (kolejka rezerwacji albo pula dostepnych), bez dublowania kodu
    id_rez = zwolnij_nosnik(db, id_nosnik)
    st = db.execute(text("SELECT status FROM nosnik WHERE id_nosnik = :n"), {"n": id_nosnik}).scalar_one()
    return {"id_nosnik": id_nosnik, "numer_inwentarzowy": d.numer_inwentarzowy,
            "status": st, "przydzielono_rezerwacji": id_rez}


@router.patch("/nosniki/{id_nosnik}")
def edytuj_nosnik(id_nosnik: int, d: NosnikUpdate, db: Session = Depends(get_db, scope="function")):
    n = db.execute(text("SELECT status FROM nosnik WHERE id_nosnik = :n FOR UPDATE"),
                   {"n": id_nosnik}).mappings().first()
    if n is None:
        raise _nie_znaleziono("nosnik")
    if n["status"] in ("wypozyczony", "zarezerwowany"):
        raise HTTPException(status.HTTP_409_CONFLICT,
                            f"Nosnik ma status '{n['status']}' - zmiany sa mozliwe po zwrocie / zwolnieniu rezerwacji")
    if d.status == "wycofany":
        db.execute(text("UPDATE nosnik SET status = 'wycofany', is_active = false, "
                        "stan_techniczny = COALESCE(:st, stan_techniczny) WHERE id_nosnik = :n"),
                   {"st": d.stan_techniczny, "n": id_nosnik})
    elif d.status == "uszkodzony" or d.stan_techniczny == "uszkodzony":
        zwolnij_nosnik(db, id_nosnik, "uszkodzony")
    elif d.status == "dostepny":
        db.execute(text("UPDATE nosnik SET is_active = true WHERE id_nosnik = :n"), {"n": id_nosnik})
        zwolnij_nosnik(db, id_nosnik, d.stan_techniczny)  # kolejka albo pula dostepnych
    else:  # sama zmiana stanu technicznego
        db.execute(text("UPDATE nosnik SET stan_techniczny = :st WHERE id_nosnik = :n"),
                   {"st": d.stan_techniczny, "n": id_nosnik})
    return dict(db.execute(text("""SELECT id_nosnik, numer_inwentarzowy, stan_techniczny, status, is_active
                                   FROM nosnik WHERE id_nosnik = :n"""), {"n": id_nosnik}).mappings().one())


@router.delete("/nosniki/{id_nosnik}")
def usun_nosnik(id_nosnik: int, db: Session = Depends(get_db, scope="function")):
    """Wycofanie egzemplarza z obiegu (miekkie usuniecie)."""
    n = db.execute(text("SELECT status FROM nosnik WHERE id_nosnik = :n FOR UPDATE"),
                   {"n": id_nosnik}).mappings().first()
    if n is None:
        raise _nie_znaleziono("nosnik")
    if n["status"] in ("wypozyczony", "zarezerwowany"):
        raise HTTPException(status.HTTP_409_CONFLICT,
                            f"Nie mozna wycofac nosnika o statusie '{n['status']}'")
    db.execute(text("UPDATE nosnik SET status = 'wycofany', is_active = false WHERE id_nosnik = :n"),
               {"n": id_nosnik})
    return {"id_nosnik": id_nosnik, "status": "wycofany", "is_active": False}
