"""Ustalenia z 13.12: limit 7 dni i 5 aktywnych wypozyczen, dwie sciezki zamowienia
(kurier / punkt) ze statusem 'anulowane', platnosci online i na miejscu, terminy
(15 min na platnosc online, 48 h na odbior w punkcie, 24 h na zamowienie przydzielonego nosnika)."""
import psycopg
import pytest

KURIER_ONLINE = {"id_film": 1, "id_format": 2, "liczba_dni": 3, "sposob_odbioru": "kurier",
                 "sposob_platnosci": "online", "id_adres": 2}           # Incepcja BR, adres Marii
PUNKT = lambda film, fmt: {"id_film": film, "id_format": fmt, "liczba_dni": 2, "sposob_odbioru": "punkt"}


def _zamow(client, h, **zm):
    return client.post("/wypozyczenia", json={**KURIER_ONLINE, **zm}, headers=h)


def _status(client, pracownik, w, s, **x):
    return client.patch(f"/wypozyczenia/{w}/status", json={"status": s, **x}, headers=pracownik)


def _online(client, h, **cel):
    return client.post("/platnosci/online", json={"metoda": "blik", **cel}, headers=h)


def _symuluj(client, h, p, wynik="sukces"):
    return client.post(f"/platnosci/{p}/symuluj", json={"wynik": wynik}, headers=h)


# ---- limity ------------------------------------------------------------------
def test_limit_pieciu_aktywnych_wypozyczen(client, maria):
    # Maria ma juz 1 aktywne wypozyczenie (wyp. 2), wiec moze zamowic jeszcze 4
    ids = []
    for film, fmt in [(1, 1), (1, 2), (3, 2), (3, 3)]:
        r = client.post("/wypozyczenia", json=PUNKT(film, fmt), headers=maria)
        assert r.status_code == 201
        ids.append(r.json()["id_wypozyczenie"])
    r = client.post("/wypozyczenia", json=PUNKT(4, 3), headers=maria)
    assert r.status_code == 409 and "limit" in r.json()["detail"]
    # anulowane zamowienie nie liczy sie do limitu
    assert client.post(f"/wypozyczenia/{ids[0]}/anuluj", headers=maria).status_code == 200
    assert client.post("/wypozyczenia", json=PUNKT(4, 3), headers=maria).status_code == 201


# ---- kurier z platnoscia online ----------------------------------------------
def test_kurier_online_pelna_sciezka(client, maria, tomasz, pracownik, sql):
    r = _zamow(client, maria)
    assert r.status_code == 201
    b = r.json()
    assert b["status"] == "oczekuje_na_platnosc" and b["do_zaplaty"] == 30.0 and b["oplac_do_minut"] == 15
    w = b["id_wypozyczenie"]
    assert _status(client, pracownik, w, "wyslano").status_code == 409                   # nieoplacone
    assert client.post("/platnosci", json={"id_wypozyczenie": w, "metoda": "gotowka"},
                       headers=pracownik).status_code == 409                             # oplaca sie online

    p1 = _online(client, maria, id_wypozyczenie=w).json()
    assert (p1["status"], p1["kanal"], p1["kwota"]) == ("oczekujaca", "online", 30.0)
    assert _symuluj(client, maria, p1["id_platnosc"], "porazka").json()["status"] == "nieudana"
    assert sql(f"SELECT status FROM wypozyczenie WHERE id_wypozyczenie = {w}") == [("oczekuje_na_platnosc",)]

    p2 = _online(client, maria, id_wypozyczenie=w, metoda="karta_online").json()["id_platnosc"]
    assert _symuluj(client, tomasz, p2).status_code == 404                               # cudza platnosc
    r = _symuluj(client, maria, p2)
    assert r.status_code == 200 and r.json()["status"] == "zrealizowana"
    assert _symuluj(client, maria, p2).status_code == 409                                # juz rozliczona
    assert _online(client, maria, id_wypozyczenie=w).status_code == 409                  # nie czeka na platnosc
    assert sql(f"SELECT status FROM wypozyczenie WHERE id_wypozyczenie = {w}") == [("w_przygotowaniu",)]
    assert sql(f"SELECT id_pracownik, metoda FROM platnosc WHERE id_platnosc = {p2}") == [(None, "karta_online")]

    assert _status(client, pracownik, w, "wyslano").status_code == 200
    r = _status(client, pracownik, w, "dostarczono")
    assert r.status_code == 200 and r.json()["platnosc"] is None                         # oplacone wczesniej
    assert sql(f"SELECT termin_zwrotu - CURRENT_DATE FROM wypozyczenie WHERE id_wypozyczenie = {w}") == [(3,)]


def test_platnosc_online_tylko_dla_zamowien_online(client, maria):
    w = client.post("/wypozyczenia", json=PUNKT(1, 2), headers=maria).json()["id_wypozyczenie"]
    assert _online(client, maria, id_wypozyczenie=w).status_code == 409
    assert _online(client, maria, id_wypozyczenie=999).status_code == 404
    assert client.post("/platnosci/online", json={"id_wypozyczenie": w, "metoda": "gotowka"},
                       headers=maria).status_code == 422


# ---- anulowanie --------------------------------------------------------------
def test_anulowanie_przez_klienta_zwraca_platnosc_online(client, maria, tomasz, pracownik, sql):
    w = _zamow(client, maria).json()["id_wypozyczenie"]
    _symuluj(client, maria, _online(client, maria, id_wypozyczenie=w).json()["id_platnosc"])
    assert client.post(f"/wypozyczenia/{w}/anuluj", headers=tomasz).status_code == 404  # cudze
    r = client.post(f"/wypozyczenia/{w}/anuluj", headers=maria)
    assert r.status_code == 200 and r.json()["zwrot_platnosci"] == 30.0
    assert sql(f"SELECT status FROM wypozyczenie WHERE id_wypozyczenie = {w}") == [("anulowane",)]
    assert sql(f"SELECT status FROM platnosc WHERE id_wypozyczenie = {w}") == [("zwrocona",)]
    assert sql("SELECT status FROM nosnik WHERE numer_inwentarzowy = 'BR-0001'") == [("dostepny",)]
    assert client.post(f"/wypozyczenia/{w}/anuluj", headers=maria).status_code == 409   # juz anulowane
    # zwrocona platnosc nie liczy sie do sprzedazy
    suma = sum(x["suma"] for x in client.get("/platnosci/sprzedaz", headers=pracownik).json())
    assert suma == 28 + 30 + 7.5 + 36 + 12 + 28 + 42 + 32


def test_nie_mozna_anulowac_po_wyslaniu_ale_pracownik_moze_przed(client, tomasz, maria, pracownik, sql):
    assert _status(client, pracownik, 3, "wyslano").status_code == 200                  # zamowienie Tomasza
    r = client.post("/wypozyczenia/3/anuluj", headers=tomasz)
    assert r.status_code == 409 and "wyslano" in r.json()["detail"]
    w = client.post("/wypozyczenia", json=PUNKT(1, 1), headers=maria).json()["id_wypozyczenie"]
    assert _status(client, pracownik, w, "gotowe_do_odbioru").status_code == 200
    assert client.post(f"/wypozyczenia/{w}/anuluj", headers=pracownik).status_code == 200
    assert sql("SELECT status FROM nosnik WHERE numer_inwentarzowy = 'DVD-0001'") == [("dostepny",)]


def test_anulowany_nosnik_trafia_do_kolejki(client, maria, tomasz, sql):
    # BR-0005 (Barbie) jest przydzielony Tomaszowi; Maria czeka w kolejce na Barbie w BR
    assert client.post("/rezerwacje", json={"id_film": 5, "id_format": 2}, headers=maria).status_code == 201
    w = client.post("/wypozyczenia", json=PUNKT(5, 2), headers=tomasz).json()["id_wypozyczenie"]
    r = client.post(f"/wypozyczenia/{w}/anuluj", headers=tomasz).json()
    assert r["nosnik_przekazany_rezerwacji"] is not None
    assert sql("SELECT status FROM nosnik WHERE id_nosnik = 11") == [("zarezerwowany",)]


# ---- terminy (zadania cykliczne) ---------------------------------------------
def test_automatyczne_anulowanie_nieoplaconych_i_nieodebranych(client, maria, pracownik, sql):
    stare_online = _zamow(client, maria).json()["id_wypozyczenie"]                     # BR-0001
    p = _online(client, maria, id_wypozyczenie=stare_online).json()["id_platnosc"]
    sql(f"UPDATE wypozyczenie SET created_at = created_at - INTERVAL '16 minutes' "
        f"WHERE id_wypozyczenie = {stare_online}", fetch=False)
    nieodebrane = client.post("/wypozyczenia", json=PUNKT(3, 2), headers=maria).json()["id_wypozyczenie"]
    assert _status(client, pracownik, nieodebrane, "gotowe_do_odbioru").status_code == 200
    # updated_at ustawia trigger - zeby "cofnac czas", wylaczamy go na chwile
    sql("ALTER TABLE wypozyczenie DISABLE TRIGGER trg_wypozyczenie_updated_at; "
        f"UPDATE wypozyczenie SET updated_at = updated_at - INTERVAL '49 hours' WHERE id_wypozyczenie = {nieodebrane}; "
        "ALTER TABLE wypozyczenie ENABLE TRIGGER trg_wypozyczenie_updated_at", fetch=False)
    swieze = _zamow(client, maria, id_film=3, id_format=3).json()["id_wypozyczenie"]  # w terminie

    assert client.post("/admin/anuluj-przeterminowane", headers=maria).status_code == 403
    r = client.post("/admin/anuluj-przeterminowane", headers=pracownik).json()
    assert r["anulowane_zamowienia"] == 2
    statusy = dict(sql("SELECT id_wypozyczenie, status FROM wypozyczenie "
                       f"WHERE id_wypozyczenie IN ({stare_online}, {nieodebrane}, {swieze})"))
    assert statusy == {stare_online: "anulowane", nieodebrane: "anulowane", swieze: "oczekuje_na_platnosc"}
    assert _symuluj(client, maria, p).status_code == 409             # spozniona platnosc nie zostanie pobrana
    assert sql(f"SELECT status FROM platnosc WHERE id_platnosc = {p}") == [("nieudana",)]
    assert client.post("/admin/anuluj-przeterminowane", headers=pracownik).json()["anulowane_zamowienia"] == 0


def test_wygasanie_przydzielonej_rezerwacji(client, maria, tomasz, pracownik, sql):
    rez_marii = client.post("/rezerwacje", json={"id_film": 5, "id_format": 2}, headers=maria).json()["id_rezerwacja"]
    moje = {x["id_rezerwacja"]: x for x in client.get("/rezerwacje/moje", headers=tomasz).json()}
    assert moje[3]["wygasa_o"] is not None and moje[3]["stan_nosnika"] == "bardzo_dobry"
    assert client.post("/admin/wygas-rezerwacje", headers=pracownik).json()["wygasle_rezerwacje"] == 0

    sql("UPDATE rezerwacja SET data_przydzielenia = CURRENT_TIMESTAMP - INTERVAL '25 hours' "
        "WHERE id_rezerwacja = 3", fetch=False)
    r = client.post("/admin/wygas-rezerwacje", headers=pracownik).json()
    assert r["wygasle_rezerwacje"] == 1 and r["szczegoly"][0]["przekazano_rezerwacji"] == rez_marii
    assert sql("SELECT status FROM rezerwacja WHERE id_rezerwacja = 3") == [("wygasla",)]
    assert sql(f"SELECT status, id_nosnik, data_przydzielenia IS NOT NULL FROM rezerwacja "
               f"WHERE id_rezerwacja = {rez_marii}") == [("przydzielona", 11, True)]
    assert client.post("/wypozyczenia", json=PUNKT(5, 2), headers=tomasz).status_code == 409   # juz nie jego
    assert client.post("/wypozyczenia", json=PUNKT(5, 2), headers=maria).status_code == 201


def test_uwaga_o_stanie_przydzielonego_nosnika(client, tomasz, sql):
    sql("UPDATE nosnik SET stan_techniczny = 'zadowalajacy' WHERE id_nosnik = 11", fetch=False)
    moje = {x["id_rezerwacja"]: x for x in client.get("/rezerwacje/moje", headers=tomasz).json()}
    assert "slady uzytkowania" in moje[3]["uwaga"]


# ---- kara oplacana online ----------------------------------------------------
def test_kara_oplacona_online_odblokowuje_klienta(client, jan, maria, pracownik, sql):
    assert _online(client, jan, id_kara=1).status_code == 409        # przed zwrotem kwota nie jest ostateczna
    client.post("/wypozyczenia/1/zwrot", json={"stan_techniczny": "dobry"}, headers=pracownik)
    assert _online(client, maria, id_kara=1).status_code == 404      # cudza kara
    p = _online(client, jan, id_kara=1).json()
    assert p["kwota"] == 4.5 and p["typ"] == "kara"
    assert _symuluj(client, jan, p["id_platnosc"]).json()["status"] == "zrealizowana"
    assert sql("SELECT status FROM kara WHERE id_kara = 1") == [("oplacona",)]
    assert client.post("/wypozyczenia", json=PUNKT(1, 1), headers=jan).status_code == 201


# ---- ograniczenia w bazie ------------------------------------------------------
def test_baza_pilnuje_spojnosci_platnosci(sql):
    with pytest.raises(psycopg.errors.CheckViolation):      # platnosc online nie ma pracownika
        sql("INSERT INTO platnosc (id_wypozyczenie, id_pracownik, kanal, metoda, kwota, status) "
            "VALUES (3, 1, 'online', 'blik', 30, 'oczekujaca')", fetch=False)
    with pytest.raises(psycopg.errors.CheckViolation):      # gotowka nie jest metoda online
        sql("INSERT INTO platnosc (id_wypozyczenie, kanal, metoda, kwota) VALUES (3, 'online', 'gotowka', 30)",
            fetch=False)
    with pytest.raises(psycopg.errors.UniqueViolation):     # wypozyczenie 1 jest juz oplacone
        sql("INSERT INTO platnosc (id_wypozyczenie, id_pracownik, kanal, metoda, kwota) "
            "VALUES (1, 1, 'na_miejscu', 'karta', 28)", fetch=False)
    assert sql("SELECT DISTINCT typ FROM platnosc ORDER BY typ") == [("kara",), ("wypozyczenie",)]


def test_baza_pilnuje_sciezek_zamowienia(sql):
    with pytest.raises(psycopg.errors.CheckViolation):      # punkt nie ma statusu 'wyslano'
        sql("UPDATE wypozyczenie SET status = 'wyslano' WHERE id_wypozyczenie = 1", fetch=False)
    with pytest.raises(psycopg.errors.CheckViolation):      # wydany nosnik musi miec termin zwrotu
        sql("UPDATE wypozyczenie SET status = 'dostarczono' WHERE id_wypozyczenie = 3", fetch=False)
