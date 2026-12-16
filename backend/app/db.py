from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from .config import settings

engine = create_engine(settings.database_url, pool_pre_ping=True)


def get_db():
    """Sesja na jedno zadanie HTTP.
    Zmiany sa zatwierdzane (commit) po poprawnym zakonczeniu endpointu,
    a przy wyjatku wykonywany jest rollback - dzieki temu kazda transakcja
    jest atomowa."""
    with Session(engine) as session:
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
