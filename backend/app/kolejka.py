from typing import Optional

from sqlalchemy import text
from sqlalchemy.orm import Session


def zwolnij_nosnik(db: Session, id_nosnik: int, stan_techniczny: Optional[str] = None) -> Optional[int]:
    """Nosnik wrocil do wypozyczalni (zwrot albo anulowanie przydzialu).
    - uszkodzony: wylaczony z obiegu, nikomu nie jest przydzielany,
    - sprawny: trafia do pierwszej osoby z kolejki na ten film (w tym samym
      lub dowolnym formacie), a gdy nikt nie czeka - wraca do puli dostepnych.
    Zwraca id przydzielonej rezerwacji albo None.
    SKIP LOCKED: rezerwacja, ktora inna transakcja wlasnie przetwarza, jest pomijana."""
    if stan_techniczny == "uszkodzony":
        db.execute(text("UPDATE nosnik SET stan_techniczny = 'uszkodzony', status = 'uszkodzony' "
                        "WHERE id_nosnik = :n"), {"n": id_nosnik})
        return None

    id_rezerwacja = db.execute(text("""
        SELECT r.id_rezerwacja
        FROM rezerwacja r
        JOIN nosnik n ON n.id_nosnik = :n
        WHERE r.id_film = n.id_film AND r.status = 'oczekujaca'
          AND (r.id_format IS NULL OR r.id_format = n.id_format)
        ORDER BY r.data_rezerwacji, r.id_rezerwacja
        LIMIT 1
        FOR UPDATE OF r SKIP LOCKED"""), {"n": id_nosnik}).scalar()

    if id_rezerwacja is not None:
        # od data_przydzielenia klient ma settings.rezerwacja_godziny na zlozenie zamowienia
        db.execute(text("UPDATE rezerwacja SET id_nosnik = :n, status = 'przydzielona', "
                        "data_przydzielenia = CURRENT_TIMESTAMP WHERE id_rezerwacja = :r"),
                   {"n": id_nosnik, "r": id_rezerwacja})
        nowy_status = "zarezerwowany"
    else:
        nowy_status = "dostepny"

    db.execute(text("UPDATE nosnik SET status = :s, stan_techniczny = COALESCE(:stan, stan_techniczny) "
                    "WHERE id_nosnik = :n"), {"s": nowy_status, "stan": stan_techniczny, "n": id_nosnik})
    return id_rezerwacja
