from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    database_url: str = "postgresql+psycopg://wypozyczalnia:wypozyczalnia@localhost:5432/wypozyczalnia"
    jwt_secret: str  # wymagany: ustaw JWT_SECRET w backend/.env (min. 32 znaki), brak wartosci domyslnej

    @field_validator("jwt_secret")
    @classmethod
    def sekret_dlugi_na_tyle(cls, v: str) -> str:
        if len(v) < 32:
            raise ValueError("JWT_SECRET musi miec co najmniej 32 znaki")
        return v

    koszt_dostawy_kurier: float = 12.00  # zl, doliczane przy odbiorze kurierem
    max_dni_wypozyczenia: int = 7        # maksymalna dlugosc jednego wypozyczenia
    max_aktywnych_wypozyczen: int = 5    # ile niezakonczonych wypozyczen moze miec naraz jeden klient
    platnosc_online_minuty: int = 15     # czas na oplacenie zamowienia z platnoscia online
    odbior_w_punkcie_godziny: int = 48   # czas na odbior zamowienia gotowego w punkcie
    rezerwacja_godziny: int = 24         # czas na zamowienie nosnika przydzielonego z kolejki
    scheduler_enabled: bool = True   # zadania cykliczne: kary (codziennie), terminy (co minute)
    kary_godzina: int = 0
    kary_minuta: int = 5

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


settings = Settings()
