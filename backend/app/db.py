from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from .config import settings

engine = create_engine(settings.database_url, pool_pre_ping=True)


def get_db():
    """Sesja na jedno zadanie HTTP.
    Zmiany sa zatwierdzane (commit) po poprawnym zakonczeniu endpointu,
    a przy wyjatku wykonywany jest rollback - dzieki temu kazda transakcja
    jest atomowa.
    Zaleznosc MUSI byc uzywana jako Depends(get_db, scope="function"): wtedy
    commit nastepuje PRZED wyslaniem odpowiedzi (domyslnie FastAPI robi to
    dopiero po jej wyslaniu, wiec klient moglby dostac 201 przed zapisem)."""
    with Session(engine) as session:
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
