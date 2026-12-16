from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import text
from sqlalchemy.orm import Session

from .db import get_db

router = APIRouter(tags=["katalog"])

# T1: wyszukiwanie filmow. Filtry opcjonalne (NULL = pomijany); CAST() jest
# potrzebny, zeby PostgreSQL znal typ parametru przy NULL. Wynik: filmy z
# najwieksza liczba dostepnych egzemplarzy na gorze, potem alfabetycznie.
SQL_FILMY = text("""
SELECT * FROM (
    SELECT f.id_film, f.tytul, f.rok_produkcji, d.nazwa AS dystrybutor,
           (SELECT ROUND(AVG(o.ocena), 2) FROM ocena o WHERE o.id_film = f.id_film) AS srednia_ocena,
           COALESCE((SELECT SUM(v.dostepne) FROM v_dostepnosc_filmow v
                     WHERE v.id_film = f.id_film
                       AND (CAST(:id_format AS int) IS NULL OR v.id_format = CAST(:id_format AS int))), 0)::int AS dostepne,
           (SELECT MIN(v.cena_za_dobe) FROM v_dostepnosc_filmow v
            WHERE v.id_film = f.id_film
              AND (CAST(:id_format AS int) IS NULL OR v.id_format = CAST(:id_format AS int))) AS cena_od,
           COALESCE((
               SELECT json_agg(json_build_object(
                          'id_format', v.id_format, 'format', v.format,
                          'cena_za_dobe', v.cena_za_dobe, 'dostepne', v.dostepne)
                      ORDER BY v.id_format)
               FROM v_dostepnosc_filmow v
               WHERE v.id_film = f.id_film
                 AND (CAST(:id_format AS int) IS NULL OR v.id_format = CAST(:id_format AS int))
           ), '[]'::json) AS formaty
    FROM film f
    JOIN dystrybutor d ON d.id_dystrybutor = f.id_dystrybutor
    WHERE f.is_active
      AND (CAST(:tytul AS text) IS NULL OR f.tytul ILIKE '%' || CAST(:tytul AS text) || '%')
      AND (CAST(:id_gatunek AS int) IS NULL OR EXISTS (
            SELECT 1 FROM gatunek_film gf
            WHERE gf.id_film = f.id_film AND gf.id_gatunek = CAST(:id_gatunek AS int)))
      AND (CAST(:id_format AS int) IS NULL OR EXISTS (
            SELECT 1 FROM v_dostepnosc_filmow v
            WHERE v.id_film = f.id_film AND v.id_format = CAST(:id_format AS int)))
      AND ((CAST(:osoba AS text) IS NULL AND CAST(:rola AS text) IS NULL) OR EXISTS (
            SELECT 1 FROM osoba_film ofi
            JOIN osoba o ON o.id_osoba = ofi.id_osoba
            WHERE ofi.id_film = f.id_film
              AND (CAST(:rola AS text) IS NULL OR ofi.rola = CAST(:rola AS text))
              AND (CAST(:osoba AS text) IS NULL
                   OR (o.imie || ' ' || o.nazwisko) ILIKE '%' || CAST(:osoba AS text) || '%')))
) q
WHERE NOT CAST(:tylko_dostepne AS boolean) OR q.dostepne > 0
ORDER BY q.dostepne DESC, q.tytul
""")


@router.get("/filmy")
def lista_filmow(
    tytul: Optional[str] = None,
    id_gatunek: Optional[int] = None,
    id_format: Optional[int] = None,
    osoba: Optional[str] = None,
    rola: Optional[Literal["rezyser", "aktor"]] = None,
    tylko_dostepne: bool = False,
    db: Session = Depends(get_db, scope="function"),
):
    """Katalog z filtrami: tytul, gatunek, format, osoba (aktor/rezyser, opcjonalnie z rola)."""
    rows = db.execute(SQL_FILMY, {
        "tytul": tytul or None, "id_gatunek": id_gatunek, "id_format": id_format,
        "osoba": osoba or None, "rola": rola, "tylko_dostepne": tylko_dostepne,
    }).mappings().all()
    return [dict(r) for r in rows]


@router.get("/gatunki")
def gatunki(db: Session = Depends(get_db, scope="function")):
    return [dict(r) for r in db.execute(text(
        "SELECT id_gatunek, nazwa FROM gatunek WHERE is_active ORDER BY nazwa")).mappings().all()]


@router.get("/formaty")
def formaty(db: Session = Depends(get_db, scope="function")):
    return [dict(r) for r in db.execute(text(
        """SELECT id_format, nazwa, cena_za_dobe, stawka_kary_za_dobe
           FROM format WHERE is_active ORDER BY id_format""")).mappings().all()]


@router.get("/filmy/{id_film}")
def szczegoly_filmu(id_film: int, db: Session = Depends(get_db, scope="function")):
    """Karta filmu: opis, gatunki, obsada i dostepnosc w podziale na formaty."""
    f = db.execute(text("""
        SELECT f.id_film, f.tytul, f.opis, f.rok_produkcji, d.nazwa AS dystrybutor,
               (SELECT ROUND(AVG(o.ocena), 2) FROM ocena o WHERE o.id_film = f.id_film) AS srednia_ocena
        FROM film f JOIN dystrybutor d ON d.id_dystrybutor = f.id_dystrybutor
        WHERE f.id_film = :f AND f.is_active"""), {"f": id_film}).mappings().first()
    if f is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Nie ma takiego filmu")
    gatunki = db.execute(text("""SELECT g.id_gatunek, g.nazwa FROM gatunek_film gf
                                 JOIN gatunek g ON g.id_gatunek = gf.id_gatunek
                                 WHERE gf.id_film = :f ORDER BY g.nazwa"""), {"f": id_film}).mappings().all()
    osoby = db.execute(text("""SELECT o.id_osoba, o.imie, o.nazwisko, ofi.rola FROM osoba_film ofi
                               JOIN osoba o ON o.id_osoba = ofi.id_osoba
                               WHERE ofi.id_film = :f ORDER BY ofi.rola, o.nazwisko"""), {"f": id_film}).mappings().all()
    formaty = db.execute(text("""SELECT id_format, format, cena_za_dobe, liczba_egzemplarzy, dostepne
                                 FROM v_dostepnosc_filmow WHERE id_film = :f ORDER BY id_format"""),
                         {"f": id_film}).mappings().all()
    return {**f, "gatunki": [dict(r) for r in gatunki], "osoby": [dict(r) for r in osoby],
            "formaty": [dict(r) for r in formaty]}
