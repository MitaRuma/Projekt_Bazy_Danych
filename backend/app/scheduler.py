import logging

from apscheduler.schedulers.background import BackgroundScheduler
from sqlalchemy.orm import Session

from .config import settings
from .db import engine
from .kary import nalicz_kary

log = logging.getLogger("scheduler")


def _job():
    with Session(engine) as db, db.begin():  # commit po sukcesie, rollback przy bledzie
        wynik = nalicz_kary(db)
    log.info("Naliczanie kar: %s", wynik)


def start() -> BackgroundScheduler | None:
    if not settings.scheduler_enabled:
        return None
    sch = BackgroundScheduler()
    sch.add_job(_job, "cron", hour=settings.kary_godzina, minute=settings.kary_minuta,
                id="nalicz_kary", misfire_grace_time=3600, coalesce=True)
    sch.start()
    return sch
