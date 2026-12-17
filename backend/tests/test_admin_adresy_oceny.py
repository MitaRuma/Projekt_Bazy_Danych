NOWY_FILM = {"tytul": "Dune: Part Two", "opis": "Dalszy ciag.", "rok_produkcji": 2024, "id_dystrybutor": 3,
             "gatunki": [1], "osoby": [{"id_osoba": 13, "rola": "rezyser"}, {"id_osoba": 15, "rola": "aktor"}]}


# ---- uprawnienia ----------------------------------------------------------
def test_panel_tylko_dla_pracownika(client, maria):
    assert client.get("/admin/nosniki", headers=maria).status_code == 403
    assert client.post("/admin/filmy", json=NOWY_FILM, headers=maria).status_code == 403
    assert client.get("/admin/nosniki").status_code == 401
    assert client.get("/pracownik/zalegle", headers=maria).status_code == 403


# ---- filmy ----------------------------------------------------------------
def test_dodanie_filmu_widoczne_w_katalogu(client, pracownik):
    r = client.post("/admin/filmy", json=NOWY_FILM, headers=pracownik)
    assert r.status_code == 201
    f = client.get(f"/filmy/{r.json()['id_film']}").json()
    assert f["tytul"] == "Dune: Part Two" and [g["nazwa"] for g in f["gatunki"]] == ["Sci-Fi"]
    assert client.get("/filmy", params={"tytul": "part two"}).json()[0]["dostepne"] == 0


def test_walidacja_filmu(client, pracownik):
    zle = lambda **zm: client.post("/admin/filmy", json={**NOWY_FILM, **zm}, headers=pracownik).status_code
    assert zle(rok_produkcji=1700) == 422
    assert zle(tytul="   ") == 422
    assert zle(gatunki=[]) == 422
    assert zle(gatunki=[1, 1]) == 422
    assert zle(osoby=[{"id_osoba": 15, "rola": "aktor"}]) == 422            # brak rezysera
    assert zle(osoby=[{"id_osoba": 13, "rola": "producent"}]) == 422
    assert zle(id_dystrybutor=999) == 422
    assert zle(gatunki=[999]) == 422
    assert zle(osoby=[{"id_osoba": 999, "rola": "rezyser"}]) == 422


def test_nieudany_zapis_filmu_nie_zostawia_smieci(client, pracownik, sql):
    przed = sql("SELECT COUNT(*) FROM film")
    client.post("/admin/filmy", json={**NOWY_FILM, "gatunki": [999]}, headers=pracownik)
    assert sql("SELECT COUNT(*) FROM film") == przed     # rollback calej transakcji


def test_edycja_filmu(client, pracownik):
    r = client.patch("/admin/filmy/1", json={"tytul": "Incepcja (2010)", "gatunki": [1, 2]}, headers=pracownik)
    assert r.status_code == 200
    f = client.get("/filmy/1").json()
    assert f["tytul"] == "Incepcja (2010)" and len(f["gatunki"]) == 2 and len(f["osoby"]) == 2   # obsada bez zmian
    assert client.patch("/admin/filmy/1", json={"tytul": None}, headers=pracownik).status_code == 422
    assert client.patch("/admin/filmy/1", json={"rok_produkcji": 3000}, headers=pracownik).status_code == 422
    assert client.patch("/admin/filmy/999", json={"tytul": "X"}, headers=pracownik).status_code == 404


def test_usuniecie_filmu_anuluje_kolejke(client, pracownik):
    r = client.delete("/admin/filmy/2", headers=pracownik).json()
    assert r["anulowane_rezerwacje"] == 2
    assert all(f["tytul"] != "Pulp Fiction" for f in client.get("/filmy").json())
    assert client.get("/filmy/2").status_code == 404
    assert client.delete("/admin/filmy/2", headers=pracownik).status_code == 404


def test_usunietego_filmu_nie_mozna_wypozyczyc(client, pracownik, maria):
    # film 1 ma wolny egzemplarz DVD-0001; po usunieciu z katalogu nie wolno go wypozyczyc
    assert client.delete("/admin/filmy/1", headers=pracownik).status_code == 200
    r = client.post("/wypozyczenia", headers=maria, json={
        "id_film": 1, "id_format": 1, "liczba_dni": 2, "sposob_odbioru": "punkt"})
    assert r.status_code == 404


def test_usuniecie_filmu_zwalnia_przydzielony_nosnik(client, pracownik, tomasz, sql):
    # seed: Tomasz ma przydzielony egzemplarz BR-0005 (id 11) filmu 5 (rezerwacja 3)
    r = client.delete("/admin/filmy/5", headers=pracownik).json()
    assert r["anulowane_rezerwacje"] == 1 and r["zwolnione_nosniki"] == [11]
    assert sql("SELECT status FROM rezerwacja WHERE id_rezerwacja = 3") == [("anulowana",)]
    assert sql("SELECT status FROM nosnik WHERE id_nosnik = 11") == [("dostepny",)]
    r = client.post("/wypozyczenia", headers=tomasz, json={
        "id_film": 5, "id_format": 2, "liczba_dni": 2, "sposob_odbioru": "punkt"})
    assert r.status_code == 404


# ---- nosniki --------------------------------------------------------------
def test_nowy_nosnik_trafia_do_kolejki(client, pracownik, sql):
    # na Pulp Fiction czekaja: Tomasz (DVD, starsza) i Katarzyna (dowolny format)
    r = client.post("/admin/nosniki", json={"id_film": 2, "id_format": 1, "numer_inwentarzowy": "DVD-0100"},
                    headers=pracownik)
    assert r.status_code == 201 and r.json()["status"] == "zarezerwowany" and r.json()["przydzielono_rezerwacji"] == 1
    r = client.post("/admin/nosniki", json={"id_film": 2, "id_format": 2, "numer_inwentarzowy": "BR-0100"},
                    headers=pracownik)
    assert r.json()["przydzielono_rezerwacji"] == 2          # rezerwacja "dowolny format"
    r = client.post("/admin/nosniki", json={"id_film": 2, "id_format": 3, "numer_inwentarzowy": "UHD-0100"},
                    headers=pracownik)
    assert r.json()["status"] == "dostepny"                   # kolejka pusta


def test_walidacja_nosnika(client, pracownik):
    n = {"id_film": 1, "id_format": 1, "numer_inwentarzowy": "DVD-0001"}
    assert client.post("/admin/nosniki", json=n, headers=pracownik).status_code == 409            # duplikat numeru
    assert client.post("/admin/nosniki", json={**n, "numer_inwentarzowy": "x y"}, headers=pracownik).status_code == 422
    assert client.post("/admin/nosniki", json={**n, "numer_inwentarzowy": "N-1", "id_film": 999}, headers=pracownik).status_code == 404
    assert client.post("/admin/nosniki", json={**n, "numer_inwentarzowy": "N-1", "stan_techniczny": "uszkodzony"},
                       headers=pracownik).status_code == 422


def test_zmiany_nosnika(client, pracownik):
    zmien = lambda i, **b: client.patch(f"/admin/nosniki/{i}", json=b, headers=pracownik)
    assert zmien(2, stan_techniczny="dobry").status_code == 409                     # wypozyczony
    assert zmien(1, status="dostepny", stan_techniczny="uszkodzony").status_code == 422
    assert zmien(1).status_code == 422
    assert zmien(1, stan_techniczny="zadowalajacy").json()["stan_techniczny"] == "zadowalajacy"
    assert zmien(1, status="uszkodzony").json()["status"] == "uszkodzony"
    assert zmien(1, status="dostepny", stan_techniczny="dobry").json()["status"] == "dostepny"   # naprawiony
    w = zmien(1, status="wycofany").json()
    assert w["status"] == "wycofany" and w["is_active"] is False
    assert zmien(999, stan_techniczny="dobry").status_code == 404


def test_wycofanie_nosnika(client, pracownik):
    assert client.delete("/admin/nosniki/2", headers=pracownik).status_code == 409    # wypozyczony
    assert client.delete("/admin/nosniki/11", headers=pracownik).status_code == 409   # zarezerwowany
    assert client.delete("/admin/nosniki/1", headers=pracownik).status_code == 200
    incepcja = client.get("/filmy/1").json()["formaty"]
    assert [f["dostepne"] for f in incepcja if f["format"] == "DVD"] == [0]
    assert client.get("/admin/nosniki", params={"id_film": 1}, headers=pracownik).status_code == 200


# ---- cennik i slowniki ----------------------------------------------------
def test_zmiana_cennika_nie_zmienia_historii(client, pracownik, maria, sql):
    assert client.put("/admin/formaty/1", json={"nazwa": "DVD", "cena_za_dobe": 5, "stawka_kary_za_dobe": 2},
                      headers=pracownik).status_code == 200
    assert sql("SELECT cena_za_dobe FROM wypozyczenie WHERE id_wypozyczenie = 2") == [(4.0,)]
    r = client.post("/wypozyczenia", json={"id_film": 1, "id_format": 1, "liczba_dni": 2, "sposob_odbioru": "punkt"},
                    headers=maria)
    assert r.json()["cena_za_dobe"] == 5.0 and r.json()["koszt_wypozyczenia"] == 10.0


def test_formaty(client, pracownik):
    nowy = {"nazwa": "VHS", "cena_za_dobe": 2.5, "stawka_kary_za_dobe": 1}
    assert client.post("/admin/formaty", json=nowy, headers=pracownik).status_code == 201
    assert client.post("/admin/formaty", json=nowy, headers=pracownik).status_code == 409       # UNIQUE nazwa
    assert client.post("/admin/formaty", json={**nowy, "nazwa": "X", "cena_za_dobe": 0}, headers=pracownik).status_code == 422
    assert client.post("/admin/formaty", json={**nowy, "nazwa": "X", "stawka_kary_za_dobe": -1}, headers=pracownik).status_code == 422
    assert client.delete("/admin/formaty/1", headers=pracownik).status_code == 409              # ma nosniki
    assert client.delete("/admin/formaty/4", headers=pracownik).status_code == 200


def test_gatunki_dystrybutorzy_osoby(client, pracownik):
    h = pracownik
    assert client.post("/admin/gatunki", json={"nazwa": "Horror"}, headers=h).status_code == 201
    assert client.post("/admin/gatunki", json={"nazwa": "Horror"}, headers=h).status_code == 409
    assert client.delete("/admin/gatunki/1", headers=h).status_code == 200
    assert all(g["nazwa"] != "Sci-Fi" for g in client.get("/gatunki").json())
    assert client.delete("/admin/dystrybutorzy/1", headers=h).status_code == 409                # ma filmy
    d = client.post("/admin/dystrybutorzy", json={"nazwa": "Nowy"}, headers=h).json()
    assert client.delete(f"/admin/dystrybutorzy/{d['id_dystrybutor']}", headers=h).status_code == 200
    o = client.post("/admin/osoby", json={"imie": "Ridley", "nazwisko": "Scott"}, headers=h).json()
    assert client.put(f"/admin/osoby/{o['id_osoba']}", json={"imie": "R.", "nazwisko": "Scott"}, headers=h).status_code == 200
    assert client.put("/admin/osoby/1", json={"imie": "X", "nazwisko": "Y"}, headers=h).status_code == 404  # konto uzytkownika
    assert client.delete("/admin/osoby/1", headers=h).status_code == 404
    assert any(x["nazwisko"] == "Scott" for x in client.get("/admin/osoby", params={"q": "scott"}, headers=h).json())


# ---- adresy ---------------------------------------------------------------
def test_adresy(client, maria, tomasz):
    nowy = {"ulica": "Rynek", "nr_domu": "1A/3", "kod_pocztowy": "50-101", "miasto": "Wroclaw"}
    r = client.post("/adresy", json=nowy, headers=maria)
    assert r.status_code == 201
    aid = r.json()["id_adres"]
    assert len(client.get("/adresy/moje", headers=maria).json()) == 2
    for zle in ({"kod_pocztowy": "50101"}, {"kod_pocztowy": "5-0101"}, {"nr_domu": "dom"}, {"ulica": "  "}, {"miasto": ""}):
        assert client.post("/adresy", json={**nowy, **zle}, headers=maria).status_code == 422
    assert client.put(f"/adresy/{aid}", json={**nowy, "miasto": "Opole"}, headers=tomasz).status_code == 404   # cudzy
    assert client.put(f"/adresy/{aid}", json={**nowy, "miasto": "Opole"}, headers=maria).json()["miasto"] == "Opole"
    assert client.delete("/adresy/2", headers=maria).status_code == 409        # uzywany w aktywnym wypozyczeniu 2
    assert client.delete(f"/adresy/{aid}", headers=maria).status_code == 200
    assert client.delete(f"/adresy/{aid}", headers=maria).status_code == 404


# ---- oceny ----------------------------------------------------------------
def test_oceny(client, maria, jan):
    # Maria wypozyczyla i zwrocila Oppenheimera (wyp. 6), Pulp Fiction ma jeszcze u siebie
    assert client.put("/filmy/2/ocena", json={"ocena": 5}, headers=maria).status_code == 403
    assert client.put("/filmy/3/ocena", json={"ocena": 6}, headers=maria).status_code == 422
    assert client.put("/filmy/3/ocena", json={"ocena": 0}, headers=maria).status_code == 422
    r = client.put("/filmy/3/ocena", json={"ocena": 5, "recenzja": "Jeszcze lepszy za drugim razem."}, headers=maria)
    assert r.status_code == 200 and r.json()["ocena"] == 5          # zmiana istniejacej oceny (upsert)
    o = client.get("/filmy/3/oceny").json()
    assert o["liczba"] == 1 and o["srednia"] == 5 and o["oceny"][0]["autor"] == "mzielinska"
    assert client.put("/filmy/999/ocena", json={"ocena": 3}, headers=maria).status_code == 404
    assert client.delete("/filmy/3/ocena", headers=maria).status_code == 200
    assert client.delete("/filmy/3/ocena", headers=maria).status_code == 404
    assert client.put("/filmy/3/ocena", json={"ocena": 3}).status_code == 401


# ---- widoki pracownika ------------------------------------------------------
def test_widoki_operacyjne_pracownika(client, pracownik):
    p = client.get("/pracownik/do-przygotowania", headers=pracownik).json()
    assert [x["id_wypozyczenie"] for x in p] == [3]
    assert [x["id_wypozyczenie"] for x in client.get("/pracownik/do-wyslania", headers=pracownik).json()] == [3]
    z = client.get("/pracownik/zalegle", headers=pracownik).json()
    assert [(x["id_wypozyczenie"], x["dni_zwloki"]) for x in z] == [(4, 5), (1, 3)]
    k = client.get("/pracownik/kolejka/2", headers=pracownik).json()
    assert [(x["pozycja"], x["login"]) for x in k] == [(1, "tlewandowski"), (2, "kwojcik")]
