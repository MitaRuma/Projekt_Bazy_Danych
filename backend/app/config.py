from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    database_url: str = "postgresql+psycopg://wypozyczalnia:wypozyczalnia@localhost:5432/wypozyczalnia"
    jwt_secret: str = "dev-secret-zmien-na-wlasny-dlugi-ciag-1234567890"

    koszt_dostawy_kurier: float = 12.00  # zl, doliczane przy odbiorze kurierem
    max_dni_wypozyczenia: int = 30
    scheduler_enabled: bool = True   # codzienne naliczanie kar (T5)
    kary_godzina: int = 0
    kary_minuta: int = 5

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


settings = Settings()
