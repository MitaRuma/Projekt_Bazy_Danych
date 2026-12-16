def test_health(client):
    assert client.get("/health").json() == {"status": "ok"}


def test_rejestracja_i_logowanie(client):
    dane = {"imie": "Ewa", "nazwisko": "Nowa", "login": "enowa", "email": "Ewa.Nowa@example.com",
            "haslo": "bardzotajne1", "telefon": "+48 600 100 200"}
    r = client.post("/auth/rejestracja", json=dane)
    assert r.status_code == 201 and r.json()["rola"] == "klient"
    # login i e-mail sa unikalne
    assert client.post("/auth/rejestracja", json=dane).status_code == 409
    # logowanie loginem i e-mailem (case-insensitive)
    for u in ("enowa", "ewa.nowa@example.com"):
        assert client.post("/auth/login", data={"username": u, "password": "bardzotajne1"}).status_code == 200


def test_rejestracja_walidacja(client):
    baza = {"imie": "A", "nazwisko": "B", "login": "abc", "email": "a@b.pl", "haslo": "dlugiehaslo"}
    assert client.post("/auth/rejestracja", json={**baza, "email": "nie-email"}).status_code == 422
    assert client.post("/auth/rejestracja", json={**baza, "haslo": "krotkie"}).status_code == 422
    assert client.post("/auth/rejestracja", json={**baza, "telefon": "12345"}).status_code == 422
    assert client.post("/auth/rejestracja", json={**baza, "login": "z lokiem!"}).status_code == 422
    # rola nie moze byc przekazana z zewnatrz
    r = client.post("/auth/rejestracja", json={**baza, "rola": "pracownik"})
    assert r.status_code == 201 and r.json()["rola"] == "klient"


def test_zle_dane_logowania_i_brak_tokenu(client):
    assert client.post("/auth/login", data={"username": "akowalska", "password": "zle"}).status_code == 401
    assert client.post("/auth/login", data={"username": "nie_ma", "password": "haslo123"}).status_code == 401
    assert client.get("/auth/ja").status_code == 401
    assert client.get("/auth/ja", headers={"Authorization": "Bearer smieci"}).status_code == 401


def test_zablokowane_konto_traci_dostep(client, sql, maria):
    assert client.get("/auth/ja", headers=maria).status_code == 200
    sql("UPDATE uzytkownik SET is_active = false WHERE login = 'mzielinska'")
    assert client.get("/auth/ja", headers=maria).status_code == 401


def test_katalog_filtry(client):
    tytuly = lambda **p: [f["tytul"] for f in client.get("/filmy", params=p).json()]
    assert len(tytuly()) == 6
    assert tytuly(tytul="pulp") == ["Pulp Fiction"]
    assert set(tytuly(osoba="nolan", rola="rezyser")) == {"Incepcja", "Oppenheimer"}
    assert tytuly(osoba="DiCaprio", rola="rezyser") == []
    assert set(tytuly(osoba="DiCaprio", rola="aktor")) == {"Incepcja", "Pewnego razu w Hollywood"}
    assert "Pulp Fiction" in tytuly()
    assert "Pulp Fiction" not in tytuly(tylko_dostepne=True)
    assert set(tytuly(id_format=3)) == {"Oppenheimer", "Diuna"}
    assert client.get("/filmy", params={"rola": "producent"}).status_code == 422


def test_katalog_dostepnosc_i_sortowanie(client):
    filmy = client.get("/filmy").json()
    pulp = next(f for f in filmy if f["tytul"] == "Pulp Fiction")
    assert pulp["dostepne"] == 0 and pulp["cena_od"] == 4.0
    # filmy z najwieksza liczba dostepnych egzemplarzy na gorze
    dostepne = [f["dostepne"] for f in filmy]
    assert dostepne == sorted(dostepne, reverse=True)


def test_szczegoly_filmu(client):
    f = client.get("/filmy/1").json()
    assert f["tytul"] == "Incepcja"
    assert {g["nazwa"] for g in f["gatunki"]} == {"Sci-Fi", "Thriller"}
    assert {(o["nazwisko"], o["rola"]) for o in f["osoby"]} == {("Nolan", "rezyser"), ("DiCaprio", "aktor")}
    assert client.get("/filmy/999").status_code == 404


def test_slowniki_publiczne(client):
    assert len(client.get("/gatunki").json()) == 7
    assert [f["nazwa"] for f in client.get("/formaty").json()] == ["DVD", "Blu-ray", "4K UHD"]
