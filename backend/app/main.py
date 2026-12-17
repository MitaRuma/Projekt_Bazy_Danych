from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import DataError, IntegrityError
from sqlalchemy.orm import Session

from . import scheduler
from .admin import router as admin_router
from .adresy import router as adresy_router
from .auth import router as auth_router
from .db import get_db
from .kary import router as kary_router
from .katalog import router as katalog_router
from .oceny import router as oceny_router
from .pracownik import router as pracownik_router
from .platnosci import router as platnosci_router
from .rezerwacje import router as rezerwacje_router
from .wypozyczenia import router as wypozyczenia_router
from .zadania import router as zadania_router


@asynccontextmanager
async def lifespan(_: FastAPI):
    sch = scheduler.start()  # kary (T5) codziennie, terminy rezerwacji i zamowien co minute
    yield
    if sch:
        sch.shutdown(wait=False)


app = FastAPI(title="Wypozyczalnia filmow API", version="0.2.0", lifespan=lifespan)
for r in (auth_router, katalog_router, adresy_router, wypozyczenia_router,
          rezerwacje_router, kary_router, platnosci_router, admin_router, pracownik_router,
          oceny_router, zadania_router):
    app.include_router(r)


# Bledy bazy danych: zamiast 500 zwracamy czytelna odpowiedz
# Sesja jest juz cofnieta (rollback w get_db), wiec zadna zmiana nie zostaje.
@app.exception_handler(IntegrityError)
async def blad_integralnosci(_: Request, exc: IntegrityError):
    kod = getattr(exc.orig, "sqlstate", None)
    diag = getattr(exc.orig, "diag", None)
    nazwa = getattr(diag, "constraint_name", None) or ""
    kolumna = getattr(diag, "column_name", None) or ""
    if kod == "23505":
        return JSONResponse({"detail": "Taki rekord juz istnieje (naruszenie unikalnosci)"}, 409)
    if kod == "23503":
        return JSONResponse({"detail": "Powiazany rekord nie istnieje albo jest jeszcze uzywany"}, 409)
    if kod == "23514":
        return JSONResponse({"detail": f"Dane naruszaja regule poprawnosci ({nazwa})"}, 422)
    if kod == "23502":
        return JSONResponse({"detail": f"Brak wymaganej wartosci: {kolumna}"}, 422)
    return JSONResponse({"detail": "Operacja narusza ograniczenia bazy danych"}, 409)


@app.exception_handler(DataError)
async def blad_danych(_: Request, exc: DataError):
    return JSONResponse({"detail": "Niepoprawna wartosc danych (zly format, za dluga lub poza zakresem)"}, 422)


@app.get("/", include_in_schema=False)
def strona_glowna():
    return FileResponse(Path(__file__).parent / "static" / "index.html")


@app.get("/health", tags=["system"])
def health(db: Session = Depends(get_db, scope="function")):
    db.execute(text("SELECT 1"))
    return {"status": "ok"}
