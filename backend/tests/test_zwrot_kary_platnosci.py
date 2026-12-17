Z = lambda stan="dobry": {"stan_techniczny": stan}


def test_zwrot_w_terminie_przydziela_nosnik_z_kolejki(client, pracownik, sql):
    # wypozyczenie 2 trzyma DVD-0003 (Pulp Fiction); w kolejce pierwszy jest Tomasz (rez. 1, format DVD)
    r = client.post("/wypozyczenia/2/zwrot", json=Z(), headers=pracownik)
    assert r.status_code == 200
    b = r.json()
    assert b["kara"] is None and b["status_nosnika"] == "zarezerwowany" and b["przydzielono_rezerwacji"] == 1
    assert sql("SELECT status, id_nosnik FROM rezerwacja WHERE id_rezerwacja = 1") == [("przydzielona", 4)]
    assert sql("SELECT status FROM rezerwacja WHERE id_rezerwacja = 2") == [("oczekujaca",)]


def test_powtorny_zwrot_odrzucony(client, pracownik):
    assert client.post("/wypozyczenia/2/zwrot", json=Z(), headers=pracownik).status_code == 200
    assert client.post("/wypozyczenia/2/zwrot", json=Z(), headers=pracownik).status_code == 409
    assert client.post("/wypozyczenia/999/zwrot", json=Z(), headers=pracownik).status_code == 404
    assert client.post("/wypozyczenia/3/zwrot", json=Z(), headers=pracownik).status_code == 409  # nie dostarczono
    assert client.post("/wypozyczenia/2/zwrot", json={"stan_techniczny": "super"}, headers=pracownik).status_code == 422


def test_uszkodzony_nosnik_nie_trafia_do_kolejki(client, pracownik, sql):
    b = client.post("/wypozyczenia/2/zwrot", json=Z("uszkodzony"), headers=pracownik).json()
    assert b["status_nosnika"] == "uszkodzony" and b["przydzielono_rezerwacji"] is None
    assert sql("SELECT status FROM rezerwacja WHERE id_rezerwacja = 1") == [("oczekujaca",)]


def test_zwrot_bez_kolejki_wraca_do_puli(client, pracownik):
    b = client.post("/wypozyczenia/6/zwrot", json=Z(), headers=pracownik)  # juz zwrocone w seedzie
    assert b.status_code == 409
    b = client.post("/wypozyczenia/4/zwrot", json=Z("zadowalajacy"), headers=pracownik).json()
    assert b["status_nosnika"] == "dostepny"


def test_zwrot_po_terminie_nalicza_kare(client, pracownik):
    b = client.post("/wypozyczenia/4/zwrot", json=Z(), headers=pracownik).json()   # BR, 5 dni zwloki, 2.50/dobe
    assert b["dni_zwloki"] == 5 and b["kara"]["kwota"] == 12.5 and b["kara"]["status"] == "naliczona"


def test_zwrot_nadpisuje_kare_z_naliczania_cyklicznego(client, pracownik, sql):
    client.post("/admin/nalicz-kary", headers=pracownik)
    assert sql("SELECT kwota FROM kara WHERE id_wypozyczenie = 4") == [(12.5,)]
    # klient przetrzymal jeszcze kilka dni bez uruchomienia naliczania
    sql("UPDATE wypozyczenie SET termin_zwrotu = CURRENT_DATE - 8, data_wypozyczenia = CURRENT_DATE - 20 "
        "WHERE id_wypozyczenie = 4", fetch=False)
    client.post("/wypozyczenia/4/zwrot", json=Z(), headers=pracownik)
    assert sql("SELECT liczba_dni_zwloki, kwota FROM kara WHERE id_wypozyczenie = 4") == [(8, 20.0)]


def test_zwrot_po_numerze_inwentarzowym(client, pracownik):
    assert client.get("/pracownik/wypozyczenia/po-numerze/DVD-0003", headers=pracownik).json()["id_wypozyczenie"] == 2
    assert client.post("/wypozyczenia/zwrot-po-numerze", headers=pracownik,
                       json={"numer_inwentarzowy": "NIE-MA", **Z()}).status_code == 404
    r = client.post("/wypozyczenia/zwrot-po-numerze", headers=pracownik,
                    json={"numer_inwentarzowy": "DVD-0003", **Z()})
    assert r.status_code == 200 and r.json()["id_wypozyczenie"] == 2
    assert client.get("/pracownik/wypozyczenia/po-numerze/DVD-0003", headers=pracownik).status_code == 404


# ---- T5 -------------------------------------------------------------------
def test_naliczanie_kar_jest_idempotentne_i_aktualizuje(client, pracownik, jan, sql):
    r1 = client.post("/admin/nalicz-kary", headers=pracownik).json()
    assert r1["nowe_kary"] == 1 and r1["zaktualizowane_kary"] == 0      # nowa kara dla wyp. 4 (seed ma juz kare dla 1)
    r2 = client.post("/admin/nalicz-kary", headers=pracownik).json()
    assert r2["nowe_kary"] == 0 and r2["zaktualizowane_kary"] == 0      # nic sie nie zmienilo
    sql("UPDATE wypozyczenie SET termin_zwrotu = CURRENT_DATE - 4 WHERE id_wypozyczenie = 1", fetch=False)
    r3 = client.post("/admin/nalicz-kary", headers=pracownik).json()
    assert r3["zaktualizowane_kary"] == 1
    assert sql("SELECT liczba_dni_zwloki, kwota FROM kara WHERE id_wypozyczenie = 1") == [(4, 6.0)]
    assert client.post("/admin/nalicz-kary", headers=jan).status_code == 403


def test_procedura_sql_naliczania_kar(sql):
    sql("CALL sp_nalicz_kary()", fetch=False)
    assert sql("SELECT COUNT(*) FROM kara WHERE id_wypozyczenie IN (1, 4)") == [(2,)]


def test_oplacona_kara_nie_jest_zmieniana(client, pracownik, sql):
    sql("UPDATE kara SET status = 'oplacona' WHERE id_kara = 1", fetch=False)
    sql("UPDATE wypozyczenie SET termin_zwrotu = CURRENT_DATE - 6 WHERE id_wypozyczenie = 1", fetch=False)
    client.post("/admin/nalicz-kary", headers=pracownik)
    assert sql("SELECT liczba_dni_zwloki, kwota FROM kara WHERE id_kara = 1") == [(3, 4.5)]


# ---- platnosci i odblokowanie klienta ----------------------------------------
def test_splata_kary_odblokowuje_wypozyczanie(client, pracownik, jan):
    # kare mozna oplacic dopiero po zwrocie (wtedy kwota jest ostateczna)
    assert client.post("/platnosci", json={"id_kara": 1, "metoda": "gotowka"}, headers=pracownik).status_code == 409
    assert client.post("/wypozyczenia/1/zwrot", json=Z(), headers=pracownik).json()["kara"]["kwota"] == 4.5
    inc = {"id_film": 1, "id_format": 1, "liczba_dni": 2, "sposob_odbioru": "punkt"}
    assert client.post("/wypozyczenia", json=inc, headers=jan).status_code == 409
    p = client.post("/platnosci", json={"id_kara": 1, "metoda": "karta"}, headers=pracownik)
    assert p.status_code == 201 and p.json()["kwota"] == 4.5
    assert client.post("/platnosci", json={"id_kara": 1, "metoda": "karta"}, headers=pracownik).status_code == 409
    assert client.post("/wypozyczenia", json=inc, headers=jan).status_code == 201


def test_platnosc_za_wypozyczenie(client, pracownik, maria):
    oplac = lambda **b: client.post("/platnosci", json=b, headers=pracownik)
    assert oplac(id_wypozyczenie=3, metoda="gotowka").status_code == 422               # pobranie: tylko przy_odbiorze
    r = oplac(id_wypozyczenie=3, metoda="przy_odbiorze")           # 18 + 12 dostawy
    assert r.status_code == 201 and r.json()["kwota"] == 30.0
    assert r.json()["kanal"] == "na_miejscu" and r.json()["typ"] == "wypozyczenie"
    assert oplac(id_wypozyczenie=3, metoda="przy_odbiorze").status_code == 409         # juz oplacone
    assert oplac(id_wypozyczenie=4, metoda="gotowka").status_code == 409               # seed: oplacone przy odbiorze
    w = client.post("/wypozyczenia", json={"id_film": 1, "id_format": 2, "liczba_dni": 2,
                                           "sposob_odbioru": "punkt"}, headers=maria).json()["id_wypozyczenie"]
    assert oplac(id_wypozyczenie=w, metoda="przy_odbiorze").status_code == 422         # punkt != pobranie
    assert oplac(id_wypozyczenie=w, metoda="karta").json()["kwota"] == 12.0             # z gory, przed odbiorem
    assert oplac(id_wypozyczenie=999, metoda="gotowka").status_code == 404
    assert oplac(metoda="gotowka").status_code == 422                                   # brak celu
    assert oplac(id_wypozyczenie=1, id_kara=1, metoda="gotowka").status_code == 422     # dwa cele
    assert client.post("/platnosci", json={"id_wypozyczenie": 3, "metoda": "karta"}, headers=maria).status_code == 403


def test_sprzedaz_miesieczna(client, pracownik):
    r = client.get("/platnosci/sprzedaz", headers=pracownik)
    assert r.status_code == 200 and sum(x["suma"] for x in r.json()) == 28 + 30 + 7.5 + 36 + 12 + 28 + 42 + 32
    assert {x["kanal"] for x in r.json()} == {"na_miejscu"}
