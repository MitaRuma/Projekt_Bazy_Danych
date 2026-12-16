from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.orm import Session

from .db import get_db
from .security import require_klient

router = APIRouter(prefix="/adresy", tags=["adresy"])


@router.get("/moje")
def moje_adresy(user: dict = Depends(require_klient), db: Session = Depends(get_db, scope="function")):
    rows = db.execute(text("""SELECT id_adres, ulica, nr_domu, kod_pocztowy, miasto
                              FROM adres WHERE id_uzytkownik = :u AND is_active ORDER BY id_adres"""),
                      {"u": user["id_uzytkownik"]}).mappings().all()
    return [dict(r) for r in rows]
