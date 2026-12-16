from concurrent.futures import ThreadPoolExecutor

INCEPCJA_BR = {"id_film": 1, "id_format": 2, "liczba_dni": 3, "sposob_odbioru": "punkt"}


def test_klient_z_kara_nie_wypozyczy(client, jan):
    r = client.post("/wypozyczenia", json=INCEPCJA_BR, headers=jan)
    assert r.status_code == 409 and "nieoplacone kary" in r.json()["detail"].lower()


def test_wypozyczenie_punkt_liczy_koszt(client, sql, maria):
    r = client.post("/wypozyczenia", json=INCEPCJA_BR, headers=maria)
    assert r.status_code == 201
    b = r.json()
    assert (b["cena_za_dobe"], b["koszt_wypozyczenia"], b["koszt_dostawy"], b["do_zaplaty"]) == (6.0, 18.0, 0.0, 18.0)
    assert b["status"] == "w_przygotowaniu"
    assert sql("SELECT status FROM nosnik WHERE numer_inwentarzowy = 'BR-0001'") == [("wypozyczony",)]


def test_kurier_wymaga_wlasnego_adresu_i_dolicza_dostawe(client, maria):
    kurier = {**INCEPCJA_BR, "sposob_odbioru": "kurier"}
    assert client.post("/wypozyczenia", json=kurier, headers=maria).status_code == 422          # brak adresu
    assert client.post("/wypozyczenia", json={**kurier, "id_adres": 1}, headers=maria).status_code == 404  # cudzy adres
    assert client.post("/wypozyczenia", json={**INCEPCJA_BR, "id_adres": 2}, headers=maria).status_code == 422  # punkt + adres
    r = client.post("/wypozyczenia", json={**kurier, "id_adres": 2}, headers=maria)
    assert r.status_code == 201 and r.json()["do_zaplaty"] == 30.0


def test_walidacja_liczby_dni_i_uprawnien(client, maria, pracownik):
    for dni in (0, 31, -1):
        assert client.post("/wypozyczenia", json={**INCEPCJA_BR, "liczba_dni": dni}, headers=maria).status_code == 422
    assert client.post("/wypozyczenia", json=INCEPCJA_BR, headers=pracownik).status_code == 403
    assert client.post("/wypozyczenia", json=INCEPCJA_BR).status_code == 401


def test_brak_egzemplarza_podpowiada_kolejke(client, maria):
    r = client.post("/wypozyczenia", json={"id_film": 2, "id_format": 1, "liczba_dni": 2, "sposob_odbioru": "punkt"},
                    headers=maria)
    assert r.status_code == 409 and "kolejki" in r.json()["detail"]


def test_ostatni_egzemplarz_dostaje_tylko_jeden_klient(client, maria, tomasz):
    def zamow(h):
        return client.post("/wypozyczenia", json=INCEPCJA_BR, headers=h).status_code
    with ThreadPoolExecutor(2) as ex:
        kody = sorted(ex.map(zamow, [maria, tomasz]))
    assert kody == [201, 409]


def test_przydzielony_egzemplarz_nalezy_do_rezerwujacego(client, maria, tomasz, sql):
    barbie_br = {"id_film": 5, "id_format": 2, "liczba_dni": 2, "sposob_odbioru": "punkt"}
    # BR-0005 jest zarezerwowany dla Tomasza (seed)
    assert client.post("/wypozyczenia", json=barbie_br, headers=maria).status_code == 409
    assert client.post("/wypozyczenia", json=barbie_br, headers=tomasz).status_code == 201
    assert sql("SELECT status FROM rezerwacja WHERE id_rezerwacja = 3") == [("zrealizowana",)]


def test_obieg_statusow(client, pracownik, maria):
    st = lambda i, s: client.patch(f"/wypozyczenia/{i}/status", json={"status": s}, headers=pracownik)
    assert st(3, "wyslano").status_code == 200            # kurier: w_przygotowaniu -> wyslano
    assert st(3, "wyslano").status_code == 409            # drugi raz
    assert st(3, "dostarczono").status_code == 200
    assert st(999, "wyslano").status_code == 404
    # zamowienie z odbiorem w punkcie nie jest "wysylane"
    r = client.post("/wypozyczenia", json=INCEPCJA_BR, headers=maria).json()
    assert st(r["id_wypozyczenie"], "wyslano").status_code == 409
    assert st(r["id_wypozyczenie"], "dostarczono").status_code == 200
    assert client.patch("/wypozyczenia/3/status", json={"status": "zwrocono"}, headers=pracownik).status_code == 422


def test_listy_wypozyczen(client, maria, pracownik):
    moje = client.get("/wypozyczenia/moje", headers=maria).json()
    assert {w["id_wypozyczenie"] for w in moje} == {2, 6}
    assert client.get("/wypozyczenia", headers=maria).status_code == 403
    assert len(client.get("/wypozyczenia", headers=pracownik).json()) == 8


# ---- T3: rezerwacje ------------------------------------------------------
def test_rezerwacja_i_pozycja_w_kolejce(client, jan):
    r = client.post("/rezerwacje", json={"id_film": 2}, headers=jan)
    assert r.status_code == 201 and r.json()["pozycja_w_kolejce"] == 3
    assert client.post("/rezerwacje", json={"id_film": 2}, headers=jan).status_code == 409   # duplikat (3a)

def test_nie_mozna_rezerwowac_filmu_ktory_sie_ma_u_siebie(client, maria):
    # Maria ma Pulp Fiction wypozyczone (wyp. 2)
    r = client.post("/rezerwacje", json={"id_film": 2}, headers=maria)
    assert r.status_code == 409 and "wypozyczony" in r.json()["detail"]

def test_rezerwacja_niedozwolone_przypadki(client, maria):
    assert client.post("/rezerwacje", json={"id_film": 1}, headers=maria).status_code == 409    # jest wolny egzemplarz (3b)
    assert client.post("/rezerwacje", json={"id_film": 999}, headers=maria).status_code == 404
    assert client.post("/rezerwacje", json={"id_film": 2, "id_format": 3}, headers=maria).status_code == 404  # brak formatu


def test_anulowanie_rezerwacji(client, jan, tomasz):
    rid = client.post("/rezerwacje", json={"id_film": 2}, headers=jan).json()["id_rezerwacja"]
    assert client.delete(f"/rezerwacje/{rid}", headers=tomasz).status_code == 404     # cudza
    assert client.delete(f"/rezerwacje/{rid}", headers=jan).status_code == 200
    assert client.delete(f"/rezerwacje/{rid}", headers=jan).status_code == 409 


def test_anulowanie_przydzielonej_zwalnia_nosnik(client, tomasz, sql):
    # rezerwacja 3 trzyma BR-0005; nikt inny nie czeka na Barbie -> nosnik wraca do puli
    r = client.delete("/rezerwacje/3", headers=tomasz)
    assert r.status_code == 200
    assert sql("SELECT status FROM nosnik WHERE id_nosnik = 11") == [("dostepny",)]


def test_moje_rezerwacje(client, tomasz):
    r = {x["id_rezerwacja"]: x for x in client.get("/rezerwacje/moje", headers=tomasz).json()}
    assert r[1]["pozycja_w_kolejce"] == 1 and r[3]["status"] == "przydzielona"
