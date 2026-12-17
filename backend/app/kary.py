from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.orm import Session

from .db import get_db
from .security import require_klient, require_pracownik

router = APIRouter(tags=["kary"])

# T5: naliczanie kar. Dla kazdego wypozyczenia po terminie (nosnik wydany klientowi) tworzy kare albo
# aktualizuje kwote kary juz naliczonej. Kary oplacone i umorzone nie sa zmieniane.
# Wiersz bez zmiany liczby dni nie jest przepisywany (idempotentne wywolania).
# (xmax = 0) odroznia wiersz nowo wstawiony od zaktualizowanego.
SQL_NALICZ_KARY = text("""
INSERT INTO kara (id_wypozyczenie, liczba_dni_zwloki, kwota, status)
SELECT w.id_wypozyczenie,
       CURRENT_DATE - w.termin_zwrotu,
       (CURRENT_DATE - w.termin_zwrotu) * f.stawka_kary_za_dobe,
       'naliczona'
FROM wypozyczenie w
JOIN nosnik n ON n.id_nosnik = w.id_nosnik
JOIN format f ON f.id_format = n.id_format
WHERE w.status IN ('dostarczono', 'odebrano')
  AND w.termin_zwrotu < CURRENT_DATE
ON CONFLICT (id_wypozyczenie) DO UPDATE
    SET liczba_dni_zwloki = EXCLUDED.liczba_dni_zwloki, kwota = EXCLUDED.kwota
    WHERE kara.status = 'naliczona'
      AND kara.liczba_dni_zwloki <> EXCLUDED.liczba_dni_zwloki
RETURNING (xmax = 0) AS nowa
""")


def nalicz_kary(db: Session) -> dict:
    wiersze = db.execute(SQL_NALICZ_KARY).all()
    nowe = sum(1 for r in wiersze if r.nowa)
    suma = db.execute(text("SELECT COALESCE(SUM(kwota), 0) FROM kara WHERE status = 'naliczona'")).scalar_one()
    return {"nowe_kary": nowe, "zaktualizowane_kary": len(wiersze) - nowe,
            "suma_nieoplaconych_kar": suma}


@router.post("/admin/nalicz-kary")
def nalicz_kary_endpoint(_: dict = Depends(require_pracownik), db: Session = Depends(get_db, scope="function")):
    """Reczne uruchomienie T5. To samo wykonuje codziennie harmonogram."""
    return nalicz_kary(db)


@router.get("/kary/moje")
def moje_kary(user: dict = Depends(require_klient), db: Session = Depends(get_db, scope="function")):
    rows = db.execute(text("""
        SELECT k.id_kara, k.id_wypozyczenie, f.tytul, k.liczba_dni_zwloki, k.kwota, k.status,
               (w.status = 'zwrocono') AS mozna_oplacic
        FROM kara k
        JOIN wypozyczenie w ON w.id_wypozyczenie = k.id_wypozyczenie
        JOIN nosnik n ON n.id_nosnik = w.id_nosnik
        JOIN film f ON f.id_film = n.id_film
        WHERE w.id_uzytkownik = :u ORDER BY k.created_at DESC"""),
        {"u": user["id_uzytkownik"]}).mappings().all()
    return [dict(r) for r in rows]
