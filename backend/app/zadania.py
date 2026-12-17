"""Zadania cykliczne pilnujace terminow (uruchamiane co minute przez harmonogram,
recznie przez endpointy /admin/... - przydatne na prezentacji).

* wygasanie rezerwacji: przydzielony egzemplarz, ktorego klient nie zamowil w ciagu
  settings.rezerwacja_godziny, przechodzi do nastepnej osoby w kolejce albo do puli,
* anulowanie zamowien: nieoplacone online w ciagu settings.platnosc_online_minuty
  oraz nieodebrane w punkcie w ciagu settings.odbior_w_punkcie_godziny.

SKIP LOCKED: wiersz, ktory inna transakcja wlasnie zmienia (np. klient wlasnie placi),
jest pomijany - zostanie sprawdzony przy nastepnym uruchomieniu.
"""
from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.orm import Session

from .config import settings
from .db import get_db
from .kolejka import zwolnij_nosnik
from .security import require_pracownik
from .wypozyczenia import anuluj_wypozyczenie

router = APIRouter(prefix="/admin", tags=["zadania cykliczne"], dependencies=[Depends(require_pracownik)])


def wygas_rezerwacje(db: Session) -> dict:
    rez = db.execute(text("""
        SELECT id_rezerwacja, id_nosnik FROM rezerwacja
        WHERE status = 'przydzielona'
          AND data_przydzielenia < CURRENT_TIMESTAMP - make_interval(hours => :h)
        ORDER BY data_przydzielenia
        FOR UPDATE SKIP LOCKED"""), {"h": settings.rezerwacja_godziny}).mappings().all()
    przekazane = []
    for r in rez:
        db.execute(text("UPDATE rezerwacja SET status = 'wygasla' WHERE id_rezerwacja = :r"),
                   {"r": r["id_rezerwacja"]})
        nastepna = zwolnij_nosnik(db, r["id_nosnik"])   # kolejna osoba w kolejce albo pula dostepnych
        przekazane.append({"id_rezerwacja": r["id_rezerwacja"], "id_nosnik": r["id_nosnik"],
                           "przekazano_rezerwacji": nastepna})
    return {"wygasle_rezerwacje": len(rez), "szczegoly": przekazane}


def anuluj_przeterminowane(db: Session) -> dict:
    # 'gotowe_do_odbioru': w tym statusie wiersz nie jest juz modyfikowany, wiec updated_at
    # (ustawiany przez trigger) to chwila przygotowania zamowienia do odbioru
    ids = db.execute(text("""
        SELECT id_wypozyczenie FROM wypozyczenie
        WHERE (status = 'oczekuje_na_platnosc'
               AND created_at < CURRENT_TIMESTAMP - make_interval(mins => :m))
           OR (status = 'gotowe_do_odbioru'
               AND updated_at < CURRENT_TIMESTAMP - make_interval(hours => :h))
        ORDER BY id_wypozyczenie
        FOR UPDATE SKIP LOCKED"""),
        {"m": settings.platnosc_online_minuty, "h": settings.odbior_w_punkcie_godziny}).scalars().all()
    anulowane = [anuluj_wypozyczenie(db, i) for i in ids]
    return {"anulowane_zamowienia": len(anulowane), "szczegoly": anulowane}


@router.post("/wygas-rezerwacje")
def wygas_rezerwacje_endpoint(db: Session = Depends(get_db, scope="function")):
    """Reczne uruchomienie wygaszania przydzielonych rezerwacji (harmonogram robi to co minute)."""
    return wygas_rezerwacje(db)


@router.post("/anuluj-przeterminowane")
def anuluj_przeterminowane_endpoint(db: Session = Depends(get_db, scope="function")):
    """Reczne uruchomienie anulowania nieoplaconych i nieodebranych zamowien (harmonogram robi to co minute)."""
    return anuluj_przeterminowane(db)
