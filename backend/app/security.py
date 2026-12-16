from datetime import datetime, timedelta, timezone

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from pwdlib import PasswordHash
from sqlalchemy import text
from sqlalchemy.orm import Session

from .config import settings
from .db import get_db

password_hash = PasswordHash.recommended()  # argon2id
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/auth/login")

ALGORITHM = "HS256"
TOKEN_TTL = timedelta(hours=8)


def hash_password(plain: str) -> str:
    return password_hash.hash(plain)


def verify_password(plain: str, hashed: str) -> bool:
    return password_hash.verify(plain, hashed)


def create_token(id_uzytkownik: int, rola: str) -> str:
    payload = {
        "sub": str(id_uzytkownik),
        "rola": rola,
        "exp": datetime.now(timezone.utc) + TOKEN_TTL,
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm=ALGORITHM)


def get_current_user(token: str = Depends(oauth2_scheme), db: Session = Depends(get_db, scope="function")) -> dict:
    """Zwraca zalogowanego uzytkownika. Dane sa pobierane z bazy przy kazdym
    zadaniu, wiec zablokowanie konta (is_active = false) dziala od razu."""
    blad = HTTPException(status.HTTP_401_UNAUTHORIZED, "Nieprawidlowy lub wygasly token",
                         headers={"WWW-Authenticate": "Bearer"})
    try:
        payload = jwt.decode(token, settings.jwt_secret, algorithms=[ALGORITHM])
        id_uzytkownik = int(payload["sub"])
    except (jwt.PyJWTError, KeyError, ValueError):
        raise blad
    row = db.execute(text("""
        SELECT id_uzytkownik, login, email, rola
        FROM uzytkownik WHERE id_uzytkownik = :id AND is_active
    """), {"id": id_uzytkownik}).mappings().first()
    if row is None:
        raise blad
    return dict(row)


def require_pracownik(user: dict = Depends(get_current_user)) -> dict:
    if user["rola"] != "pracownik":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Operacja dostepna tylko dla pracownika")
    return user


def require_klient(user: dict = Depends(get_current_user)) -> dict:
    if user["rola"] != "klient":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Operacja dostepna tylko dla klienta")
    return user
