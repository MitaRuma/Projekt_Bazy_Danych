import logging

from apscheduler.schedulers.background import BackgroundScheduler
from sqlalchemy.orm import Session

from .config import settings
from .db import engine
from .kary import nalicz_kary
from .zadania import anuluj_przeterminowane, wygas_rezerwacje

log = logging.getLogger("scheduler")


def _uruchom(zadanie, nazwa: str):
    def job():
        with Session(engine) as db, db.begin():  # commit po sukcesie, rollback przy bledzie
            wynik = zadanie(db)
        log.info("%s: %s", nazwa, wynik)
    return job


def start() -> BackgroundScheduler | None:
    if not settings.scheduler_enabled:
        return None
    sch = BackgroundScheduler()
    # T5: codzienne naliczanie kar
    sch.add_job(_uruchom(nalicz_kary, "Naliczanie kar"), "cron",
                hour=settings.kary_godzina, minute=settings.kary_minuta,
                id="nalicz_kary", misfire_grace_time=3600, coalesce=True)
    # terminy: wygasanie rezerwacji (24 h) i anulowanie zamowien (15 min platnosc / 48 h odbior)
    sch.add_job(_uruchom(wygas_rezerwacje, "Wygasanie rezerwacji"), "interval", minutes=1,
                id="wygas_rezerwacje", coalesce=True, max_instances=1)
    sch.add_job(_uruchom(anuluj_przeterminowane, "Anulowanie przeterminowanych zamowien"), "interval", minutes=1,
                id="anuluj_przeterminowane", coalesce=True, max_instances=1)
    sch.start()
    return sch
