import re
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import OAuth2PasswordRequestForm
from pydantic import BaseModel, EmailStr, Field, field_validator
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .db import get_db
from .security import create_token, get_current_user, hash_password, verify_password

router = APIRouter(prefix="/auth", tags=["autoryzacja"])


class Rejestracja(BaseModel):
    imie: str = Field(min_length=1, max_length=100)
    nazwisko: str = Field(min_length=1, max_length=100)
    login: str = Field(min_length=3, max_length=50, pattern=r"^[A-Za-z0-9_.-]+$")
    email: EmailStr
    haslo: str = Field(min_length=8, max_length=128)
    telefon: Optional[str] = None

    @field_validator("telefon")
    @classmethod
    def sprawdz_telefon(cls, v):
        if v is not None and not re.fullmatch(r"\+?[0-9 ]{9,15}", v):
            raise ValueError("Telefon: 9-15 cyfr, opcjonalnie z prefiksem +")
        return v


@router.post("/rejestracja", status_code=status.HTTP_201_CREATED)
def rejestracja(dane: Rejestracja, db: Session = Depends(get_db, scope="function")):
    """Rejestracja klienta. Rola jest zawsze 'klient' - konta pracownikow
    zaklada administrator w bazie, nie da sie ich utworzyc przez API."""
    try:
        id_osoba = db.execute(text(
            "INSERT INTO osoba (imie, nazwisko) VALUES (:imie, :nazwisko) RETURNING id_osoba"),
            {"imie": dane.imie, "nazwisko": dane.nazwisko}).scalar_one()
        id_uzytkownik = db.execute(text("""
            INSERT INTO uzytkownik (id_osoba, login, email, haslo_hash, telefon, rola)
            VALUES (:id_osoba, :login, :email, :haslo_hash, :telefon, 'klient')
            RETURNING id_uzytkownik"""),
            {"id_osoba": id_osoba, "login": dane.login, "email": dane.email.lower(),
             "haslo_hash": hash_password(dane.haslo), "telefon": dane.telefon}).scalar_one()
    except IntegrityError:
        db.rollback()  # cofa tez wstawiona osobe - nie zostaje osierocony rekord
        raise HTTPException(status.HTTP_409_CONFLICT, "Login lub e-mail jest juz zajety")
    return {"id_uzytkownik": id_uzytkownik, "login": dane.login, "rola": "klient"}


@router.post("/login")
def login(form: OAuth2PasswordRequestForm = Depends(), db: Session = Depends(get_db, scope="function")):
    """Logowanie loginem lub e-mailem. Pole 'username' w formularzu Swaggera."""
    row = db.execute(text("""
        SELECT id_uzytkownik, haslo_hash, rola FROM uzytkownik
        WHERE (login = :u OR email = lower(:u)) AND is_active
    """), {"u": form.username}).mappings().first()
    # ten sam komunikat dla zlego loginu i zlego hasla - nie zdradzamy, ktore istnieje
    if row is None or not verify_password(form.password, row["haslo_hash"]):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Nieprawidlowy login lub haslo",
                            headers={"WWW-Authenticate": "Bearer"})
    return {"access_token": create_token(row["id_uzytkownik"], row["rola"]),
            "token_type": "bearer"}


@router.get("/ja")
def ja(user: dict = Depends(get_current_user)):
    return user
