"""Widoki operacyjne pracownika (WB.06) - korzystaja z widokow SQL z schema.sql."""
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import text
from sqlalchemy.orm import Session

from .config import settings
from .db import get_db
from .security import require_pracownik

router = APIRouter(prefix="/pracownik", tags=["panel pracownika"], dependencies=[Depends(require_pracownik)])


@router.get("/do-przygotowania")
def do_przygotowania(db: Session = Depends(get_db, scope="function")):
    """Zamowienia o statusie 'w_przygotowaniu' (widok v_zamowienia_do_przygotowania)."""
    return [dict(r) for r in db.execute(text(
        "SELECT * FROM v_zamowienia_do_przygotowania ORDER BY data_zamowienia, id_wypozyczenie")).mappings().all()]


@router.get("/do-wyslania")
def do_wyslania(db: Session = Depends(get_db, scope="function")):
    """Zbiorcza lista dla kuriera: tylko zamowienia z dostawa (user story pracownika nr 1)."""
    return [dict(r) for r in db.execute(text("""
        SELECT * FROM v_zamowienia_do_przygotowania WHERE sposob_odbioru = 'kurier'
        ORDER BY data_zamowienia, id_wypozyczenie""")).mappings().all()]


@router.get("/do-odbioru")
def do_odbioru(db: Session = Depends(get_db, scope="function")):
    """Zamowienia czekajace w punkcie na odbior przez klienta (status 'gotowe_do_odbioru')
    wraz z kwota do zaplaty i godzina automatycznego anulowania."""
    return [dict(r) for r in db.execute(text("""
        SELECT w.id_wypozyczenie, f.tytul, fo.nazwa AS format, n.numer_inwentarzowy,
               o.imie || ' ' || o.nazwisko AS klient, u.telefon,
               w.koszt_wypozyczenia + w.koszt_dostawy AS do_zaplaty,
               EXISTS (SELECT 1 FROM platnosc p WHERE p.id_wypozyczenie = w.id_wypozyczenie
                         AND p.status = 'zrealizowana') AS oplacone,
               w.updated_at + make_interval(hours => :h) AS anulowanie_o
        FROM wypozyczenie w
        JOIN nosnik n ON n.id_nosnik = w.id_nosnik JOIN film f ON f.id_film = n.id_film
        JOIN format fo ON fo.id_format = n.id_format
        JOIN uzytkownik u ON u.id_uzytkownik = w.id_uzytkownik JOIN osoba o ON o.id_osoba = u.id_osoba
        WHERE w.status = 'gotowe_do_odbioru'
        ORDER BY w.updated_at, w.id_wypozyczenie"""), {"h": settings.odbior_w_punkcie_godziny}).mappings().all()]


@router.get("/zalegle")
def zalegle(db: Session = Depends(get_db, scope="function")):
    """Zwroty po terminie wraz z biezaca kara (widok v_zalegle_zwroty)."""
    return [dict(r) for r in db.execute(text(
        "SELECT * FROM v_zalegle_zwroty ORDER BY dni_zwloki DESC, id_wypozyczenie")).mappings().all()]


@router.get("/kolejka/{id_film}")
def kolejka_filmu(id_film: int, db: Session = Depends(get_db, scope="function")):
    """Kolejka oczekujacych na film (widok v_kolejka_rezerwacji)."""
    return [dict(r) for r in db.execute(text("""
        SELECT k.pozycja, k.id_rezerwacja, u.login, k.id_format, k.data_rezerwacji
        FROM v_kolejka_rezerwacji k JOIN uzytkownik u ON u.id_uzytkownik = k.id_uzytkownik
        WHERE k.id_film = :f ORDER BY k.pozycja"""), {"f": id_film}).mappings().all()]


@router.get("/wypozyczenia/po-numerze/{numer}")
def wypozyczenie_po_numerze(numer: str, db: Session = Depends(get_db, scope="function")):
    """Niezakonczone wypozyczenie nosnika o podanym numerze inwentarzowym (przypadek uzycia 6.3, krok 1-2)."""
    r = db.execute(text("""
        SELECT w.id_wypozyczenie, n.numer_inwentarzowy, f.tytul, fo.nazwa AS format, w.status,
               w.termin_zwrotu, u.login AS klient
        FROM wypozyczenie w
        JOIN nosnik n ON n.id_nosnik = w.id_nosnik JOIN film f ON f.id_film = n.id_film
        JOIN format fo ON fo.id_format = n.id_format JOIN uzytkownik u ON u.id_uzytkownik = w.id_uzytkownik
        WHERE n.numer_inwentarzowy = :nr AND w.status NOT IN ('zwrocono', 'anulowane')"""),
        {"nr": numer}).mappings().first()
    if r is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Brak aktywnego wypozyczenia dla tego numeru inwentarzowego")
    return dict(r)
