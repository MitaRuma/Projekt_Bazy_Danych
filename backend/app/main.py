from contextlib import asynccontextmanager
from pathlib import Path
from typing import Optional

from fastapi import Depends, FastAPI
from fastapi.responses import FileResponse
from sqlalchemy import text
from sqlalchemy.orm import Session

from . import scheduler
from .adresy import router as adresy_router
from .auth import router as auth_router
from .db import get_db
from .kary import router as kary_router
from .platnosci import router as platnosci_router
from .rezerwacje import router as rezerwacje_router
from .wypozyczenia import router as wypozyczenia_router

@asynccontextmanager
async def lifespan(_: FastAPI):
    sch = scheduler.start()  # codzienne naliczanie kar (T5)
    yield
    if sch:
        sch.shutdown(wait=False)


app = FastAPI(title="Wypozyczalnia filmow API", version="0.1.0", lifespan=lifespan)
app.include_router(auth_router)
app.include_router(adresy_router)
app.include_router(wypozyczenia_router)
app.include_router(rezerwacje_router)
app.include_router(kary_router)
app.include_router(platnosci_router)


@app.get("/", include_in_schema=False)
def strona_glowna():
    return FileResponse(Path(__file__).parent / "static" / "index.html")


@app.get("/health", tags=["system"])
def health(db: Session = Depends(get_db)):
    db.execute(text("SELECT 1"))
    return {"status": "ok"}


# T1: wyszukiwanie filmow. Opcjonalne filtry przekazywane jako NULL,
# CAST() jest potrzebny, zeby PostgreSQL znal typ parametru.
SQL_FILMY = text("""
SELECT f.id_film, f.tytul, f.rok_produkcji, d.nazwa AS dystrybutor,
       (SELECT ROUND(AVG(o.ocena), 2) FROM ocena o WHERE o.id_film = f.id_film) AS srednia_ocena,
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
  AND (NOT CAST(:tylko_dostepne AS boolean) OR EXISTS (
        SELECT 1 FROM v_dostepnosc_filmow v
        WHERE v.id_film = f.id_film AND v.dostepne > 0
          AND (CAST(:id_format AS int) IS NULL OR v.id_format = CAST(:id_format AS int))))
ORDER BY f.tytul
""")


@app.get("/filmy", tags=["katalog"])
def lista_filmow(
    tytul: Optional[str] = None,
    id_gatunek: Optional[int] = None,
    id_format: Optional[int] = None,
    tylko_dostepne: bool = False,
    db: Session = Depends(get_db),
):
    rows = db.execute(SQL_FILMY, {
        "tytul": tytul, "id_gatunek": id_gatunek,
        "id_format": id_format, "tylko_dostepne": tylko_dostepne,
    }).mappings().all()
    return [dict(r) for r in rows]
