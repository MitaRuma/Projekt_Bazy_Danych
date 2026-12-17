-- schemat bazy (PostgreSQL 16)

CREATE OR REPLACE FUNCTION set_updated_at() RETURNS trigger AS $$
BEGIN
    NEW.updated_at = CURRENT_TIMESTAMP;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;


-- Slowniki i katalog
CREATE TABLE osoba (
    id_osoba    SERIAL PRIMARY KEY,
    imie        VARCHAR(100) NOT NULL,
    nazwisko    VARCHAR(100) NOT NULL,
    created_at  TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at  TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    is_active   BOOLEAN   NOT NULL DEFAULT TRUE
);
COMMENT ON TABLE osoba IS 'Dane osobowe tworcow filmow oraz uzytkownikow systemu';

CREATE TABLE gatunek (
    id_gatunek  SERIAL PRIMARY KEY,
    nazwa       VARCHAR(100) NOT NULL UNIQUE,
    created_at  TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at  TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    is_active   BOOLEAN   NOT NULL DEFAULT TRUE
);
COMMENT ON TABLE gatunek IS 'Slownik gatunkow filmowych';

CREATE TABLE dystrybutor (
    id_dystrybutor SERIAL PRIMARY KEY,
    nazwa          VARCHAR(200) NOT NULL,
    created_at     TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at     TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    is_active      BOOLEAN   NOT NULL DEFAULT TRUE
);
COMMENT ON TABLE dystrybutor IS 'Firmy dystrybuujace filmy';

CREATE TABLE film (
    id_film        SERIAL PRIMARY KEY,
    tytul          VARCHAR(255) NOT NULL,
    opis           TEXT,
    rok_produkcji  INT NOT NULL CHECK (rok_produkcji BETWEEN 1888 AND 2100),
    id_dystrybutor INT NOT NULL REFERENCES dystrybutor(id_dystrybutor),
    created_at     TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at     TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    is_active      BOOLEAN   NOT NULL DEFAULT TRUE
);
COMMENT ON TABLE film IS 'Glowna encja katalogu filmow';

CREATE TABLE gatunek_film (
    id_film     INT NOT NULL REFERENCES film(id_film) ON DELETE CASCADE,
    id_gatunek  INT NOT NULL REFERENCES gatunek(id_gatunek),
    created_at  TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (id_film, id_gatunek)
);
COMMENT ON TABLE gatunek_film IS 'Relacja n:n pomiedzy filmami a gatunkami';

CREATE TABLE osoba_film (
    id_film     INT NOT NULL REFERENCES film(id_film) ON DELETE CASCADE,
    id_osoba    INT NOT NULL REFERENCES osoba(id_osoba),
    rola        VARCHAR(20) NOT NULL CHECK (rola IN ('rezyser', 'aktor')),
    created_at  TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (id_film, id_osoba, rola)
);
COMMENT ON TABLE osoba_film IS 'Relacja n:n pomiedzy osobami a filmami z okresleniem roli';

CREATE TABLE format (
    id_format          SERIAL PRIMARY KEY,
    nazwa              VARCHAR(50) NOT NULL UNIQUE,
    cena_za_dobe       NUMERIC(10,2) NOT NULL CHECK (cena_za_dobe > 0),
    stawka_kary_za_dobe NUMERIC(10,2) NOT NULL CHECK (stawka_kary_za_dobe >= 0),
    created_at         TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at         TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    is_active          BOOLEAN   NOT NULL DEFAULT TRUE
);
COMMENT ON TABLE format IS 'Slownik formatow nosnikow wraz z cennikiem i stawka kary';

CREATE TABLE nosnik (
    id_nosnik            SERIAL PRIMARY KEY,
    id_film              INT NOT NULL REFERENCES film(id_film),
    id_format            INT NOT NULL REFERENCES format(id_format),
    numer_inwentarzowy   VARCHAR(50) NOT NULL UNIQUE,
    stan_techniczny      VARCHAR(30) NOT NULL DEFAULT 'bardzo_dobry'
        CHECK (stan_techniczny IN ('bardzo_dobry', 'dobry', 'zadowalajacy', 'uszkodzony')),
    status               VARCHAR(20) NOT NULL DEFAULT 'dostepny'
        CHECK (status IN ('dostepny', 'wypozyczony', 'zarezerwowany', 'uszkodzony', 'wycofany')),
    created_at           TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at           TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    is_active            BOOLEAN   NOT NULL DEFAULT TRUE
);
COMMENT ON TABLE nosnik IS 'Fizyczne egzemplarze filmow (DVD, Blu-ray, 4K)';

-- Uzytkownicy
CREATE TABLE uzytkownik (
    id_uzytkownik SERIAL PRIMARY KEY,
    id_osoba      INT NOT NULL UNIQUE REFERENCES osoba(id_osoba), -- relacja 1:1
    login         VARCHAR(50)  NOT NULL UNIQUE,
    email         VARCHAR(255) NOT NULL UNIQUE,
    haslo_hash    VARCHAR(255) NOT NULL,
    telefon       VARCHAR(20) CHECK (telefon IS NULL OR telefon ~ '^\+?[0-9 ]{9,15}$'),
    rola          VARCHAR(20) NOT NULL DEFAULT 'klient' CHECK (rola IN ('klient', 'pracownik')),
    created_at    TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at    TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    is_active     BOOLEAN   NOT NULL DEFAULT TRUE
);
COMMENT ON TABLE uzytkownik IS 'Konta klientow oraz pracownikow';

CREATE TABLE adres (
    id_adres       SERIAL PRIMARY KEY,
    id_uzytkownik  INT NOT NULL REFERENCES uzytkownik(id_uzytkownik),
    ulica          VARCHAR(150) NOT NULL,
    nr_domu        VARCHAR(20)  NOT NULL,
    kod_pocztowy   VARCHAR(6)   NOT NULL CHECK (kod_pocztowy ~ '^[0-9]{2}-[0-9]{3}$'),
    miasto         VARCHAR(100) NOT NULL,
    created_at     TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at     TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    is_active      BOOLEAN   NOT NULL DEFAULT TRUE
);
COMMENT ON TABLE adres IS 'Adresy dostawy uzytkownikow';

-- Transakcje: wypozyczenia, rezerwacje, kary, platnosci, oceny
CREATE TABLE wypozyczenie (
    id_wypozyczenie   SERIAL PRIMARY KEY,
    id_uzytkownik     INT NOT NULL REFERENCES uzytkownik(id_uzytkownik),
    id_nosnik         INT NOT NULL REFERENCES nosnik(id_nosnik),
    id_adres          INT REFERENCES adres(id_adres),
    sposob_odbioru    VARCHAR(10) NOT NULL CHECK (sposob_odbioru IN ('punkt', 'kurier')),
    -- kurier: 'online' (z gory, przed wysylka) albo 'przy_odbiorze' (pobranie); punkt: 'na_miejscu'
    sposob_platnosci  VARCHAR(15) NOT NULL CHECK (sposob_platnosci IN ('online', 'przy_odbiorze', 'na_miejscu')),
    liczba_dni        INT  NOT NULL CHECK (liczba_dni > 0),
    -- dzien wydania nosnika klientowi; termin liczony od wydania (NULL dopoki nosnik nie jest u klienta)
    data_wypozyczenia DATE,
    termin_zwrotu     DATE,
    data_zwrotu       DATE,
    -- kurier: [oczekuje_na_platnosc ->] w_przygotowaniu -> wyslano -> dostarczono -> zwrocono
    -- punkt:  w_przygotowaniu -> gotowe_do_odbioru -> odebrano -> zwrocono
    -- przed wydaniem zamowienie moze zostac anulowane (klient, pracownik albo system po uplywie czasu)
    status            VARCHAR(25) NOT NULL DEFAULT 'w_przygotowaniu'
        CHECK (status IN ('oczekuje_na_platnosc', 'w_przygotowaniu', 'gotowe_do_odbioru', 'wyslano',
                          'dostarczono', 'odebrano', 'zwrocono', 'anulowane')),
    cena_za_dobe      NUMERIC(10,2) NOT NULL CHECK (cena_za_dobe > 0),
    koszt_wypozyczenia NUMERIC(10,2) NOT NULL CHECK (koszt_wypozyczenia >= 0),
    koszt_dostawy     NUMERIC(10,2) NOT NULL DEFAULT 0 CHECK (koszt_dostawy >= 0),
    created_at        TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at        TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT chk_wyp_terminy  CHECK (termin_zwrotu > data_wypozyczenia),
    CONSTRAINT chk_wyp_zwrot    CHECK (data_zwrotu IS NULL OR data_zwrotu >= data_wypozyczenia),
    CONSTRAINT chk_wyp_adres    CHECK (sposob_odbioru <> 'kurier' OR id_adres IS NOT NULL),
    CONSTRAINT chk_wyp_status   CHECK ((status = 'zwrocono') = (data_zwrotu IS NOT NULL)),
    -- daty wydania i terminu sa ustawione dokladnie wtedy, gdy nosnik jest (albo byl) u klienta
    CONSTRAINT chk_wyp_wydanie  CHECK ((status IN ('dostarczono', 'odebrano', 'zwrocono'))
                                       = (data_wypozyczenia IS NOT NULL AND termin_zwrotu IS NOT NULL)),
    CONSTRAINT chk_wyp_platnosc CHECK ((sposob_odbioru = 'punkt') = (sposob_platnosci = 'na_miejscu')),
    CONSTRAINT chk_wyp_sciezka_kurier CHECK (sposob_odbioru = 'kurier'
                                       OR status NOT IN ('oczekuje_na_platnosc', 'wyslano', 'dostarczono')),
    CONSTRAINT chk_wyp_sciezka_punkt  CHECK (sposob_odbioru = 'punkt'
                                       OR status NOT IN ('gotowe_do_odbioru', 'odebrano')),
    CONSTRAINT chk_wyp_online   CHECK (status <> 'oczekuje_na_platnosc' OR sposob_platnosci = 'online')
);
COMMENT ON TABLE wypozyczenie IS 'Rejestr wypozyczen; cena zapisana w momencie zamowienia';

-- jeden nosnik moze miec tylko jedno niezakonczone wypozyczenie
CREATE UNIQUE INDEX uq_wypozyczenie_aktywne_nosnik
    ON wypozyczenie (id_nosnik) WHERE status NOT IN ('zwrocono', 'anulowane');

CREATE TABLE rezerwacja (
    id_rezerwacja   SERIAL PRIMARY KEY,
    id_uzytkownik   INT NOT NULL REFERENCES uzytkownik(id_uzytkownik),
    id_film         INT NOT NULL REFERENCES film(id_film),
    id_format       INT REFERENCES format(id_format), -- NULL = dowolny format
    id_nosnik       INT REFERENCES nosnik(id_nosnik), -- uzupelniane po przydzieleniu
    data_rezerwacji TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    data_przydzielenia TIMESTAMP,                   -- od tej chwili klient ma 24 h na zamowienie
    status          VARCHAR(20) NOT NULL DEFAULT 'oczekujaca'
        CHECK (status IN ('oczekujaca', 'przydzielona', 'zrealizowana', 'anulowana', 'wygasla')),
    created_at      TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at      TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT chk_rez_nosnik CHECK (status <> 'przydzielona'
                                     OR (id_nosnik IS NOT NULL AND data_przydzielenia IS NOT NULL))
);
COMMENT ON TABLE rezerwacja IS 'Kolejka oczekujacych na film (opcjonalnie w danym formacie)';

-- klient moze miec tylko jedna aktywna rezerwacje na dany film
CREATE UNIQUE INDEX uq_rezerwacja_aktywna
    ON rezerwacja (id_uzytkownik, id_film) WHERE status IN ('oczekujaca', 'przydzielona');

CREATE TABLE kara (
    id_kara           SERIAL PRIMARY KEY,
    id_wypozyczenie   INT NOT NULL UNIQUE REFERENCES wypozyczenie(id_wypozyczenie), -- 1:1
    liczba_dni_zwloki INT NOT NULL CHECK (liczba_dni_zwloki > 0),
    kwota             NUMERIC(10,2) NOT NULL CHECK (kwota >= 0),
    status            VARCHAR(20) NOT NULL DEFAULT 'naliczona'
        CHECK (status IN ('naliczona', 'oplacona', 'umorzona')),
    created_at        TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at        TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);
COMMENT ON TABLE kara IS 'Kary za przetrzymanie nosnika';

CREATE TABLE platnosc (
    id_platnosc      SERIAL PRIMARY KEY,
    id_wypozyczenie  INT REFERENCES wypozyczenie(id_wypozyczenie),
    id_kara          INT REFERENCES kara(id_kara),
    id_pracownik     INT REFERENCES uzytkownik(id_uzytkownik),   -- NULL dla platnosci online
    -- kategoria: czego dotyczy platnosc (wyliczana z kluczy obcych, nie da sie jej ustawic niezgodnie)
    typ              VARCHAR(15) GENERATED ALWAYS AS
                         (CASE WHEN id_kara IS NULL THEN 'wypozyczenie' ELSE 'kara' END) STORED,
    kanal            VARCHAR(12) NOT NULL CHECK (kanal IN ('online', 'na_miejscu')),
    metoda           VARCHAR(20) NOT NULL,
    kwota            NUMERIC(10,2) NOT NULL CHECK (kwota > 0),
    -- online: oczekujaca -> zrealizowana | nieudana; zrealizowana -> zwrocona (anulowanie zamowienia)
    status           VARCHAR(12) NOT NULL DEFAULT 'zrealizowana'
        CHECK (status IN ('oczekujaca', 'zrealizowana', 'nieudana', 'zwrocona')),
    data_platnosci   TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    created_at       TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at       TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    -- platnosc dotyczy dokladnie jednej rzeczy: wypozyczenia albo kary
    CONSTRAINT chk_platnosc_cel CHECK (num_nonnulls(id_wypozyczenie, id_kara) = 1),
    -- online: BLIK / karta przez bramke, bez pracownika; na miejscu: przyjmuje pracownik, od razu zrealizowana
    CONSTRAINT chk_platnosc_kanal CHECK (
        (kanal = 'online'     AND metoda IN ('blik', 'karta_online') AND id_pracownik IS NULL)
     OR (kanal = 'na_miejscu' AND metoda IN ('gotowka', 'karta', 'przy_odbiorze')
                              AND id_pracownik IS NOT NULL AND status = 'zrealizowana'))
);
COMMENT ON TABLE platnosc IS 'Rejestr wplat: online (bramka platnicza) i na miejscu (przyjete przez pracownika)';

-- wypozyczenie i kara moga byc oplacone (skutecznie) tylko raz
CREATE UNIQUE INDEX uq_platnosc_wypozyczenie ON platnosc (id_wypozyczenie) WHERE status = 'zrealizowana';
CREATE UNIQUE INDEX uq_platnosc_kara         ON platnosc (id_kara)         WHERE status = 'zrealizowana';

CREATE TABLE ocena (
    id_ocena       SERIAL PRIMARY KEY,
    id_uzytkownik  INT NOT NULL REFERENCES uzytkownik(id_uzytkownik),
    id_film        INT NOT NULL REFERENCES film(id_film),
    ocena          INT NOT NULL CHECK (ocena BETWEEN 1 AND 5),
    recenzja       VARCHAR(1000),
    created_at     TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at     TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (id_uzytkownik, id_film)
);
COMMENT ON TABLE ocena IS 'Oceny (1-5) i recenzje filmow';

-- Indeksy na kluczach obcych i polach filtrowanych
-- ILIKE '%fraza%' (T1) nie uzyje zwyklego B-tree, wiec indeks trigramowy (WNF.01.1)
CREATE EXTENSION IF NOT EXISTS pg_trgm;
CREATE INDEX idx_film_tytul_trgm     ON film USING gin (tytul gin_trgm_ops);
CREATE INDEX idx_film_dystrybutor    ON film (id_dystrybutor);
CREATE INDEX idx_gatunek_film_gatunek ON gatunek_film (id_gatunek);
CREATE INDEX idx_osoba_film_osoba    ON osoba_film (id_osoba);
CREATE INDEX idx_nosnik_film_format  ON nosnik (id_film, id_format, status);
CREATE INDEX idx_adres_uzytkownik    ON adres (id_uzytkownik);
CREATE INDEX idx_wyp_uzytkownik      ON wypozyczenie (id_uzytkownik);
CREATE INDEX idx_wyp_status_termin   ON wypozyczenie (status, termin_zwrotu);
CREATE INDEX idx_rez_kolejka         ON rezerwacja (id_film, status, data_rezerwacji);
CREATE INDEX idx_rez_nosnik          ON rezerwacja (id_nosnik);
CREATE INDEX idx_rez_przydzielone    ON rezerwacja (data_przydzielenia) WHERE status = 'przydzielona';
CREATE INDEX idx_platnosc_wyp        ON platnosc (id_wypozyczenie);
CREATE INDEX idx_platnosc_kara       ON platnosc (id_kara);
CREATE INDEX idx_platnosc_data       ON platnosc (data_platnosci);
CREATE INDEX idx_ocena_film          ON ocena (id_film);

-- updated_at dla wszystkich tabel, ktore maja to pole
DO $$
DECLARE t text;
BEGIN
    FOR t IN
        SELECT table_name FROM information_schema.columns
        WHERE table_schema = 'public' AND column_name = 'updated_at'
    LOOP
        EXECUTE format(
            'CREATE TRIGGER trg_%I_updated_at BEFORE UPDATE ON %I
             FOR EACH ROW EXECUTE FUNCTION set_updated_at()', t, t);
    END LOOP;
END;
$$;

-- Widoki

-- Zamowienia do przygotowania / wyslania (panel pracownika)
CREATE VIEW v_zamowienia_do_przygotowania AS
SELECT w.id_wypozyczenie,
       w.created_at::date AS data_zamowienia,
       w.sposob_odbioru,
       w.sposob_platnosci,
       w.liczba_dni,
       f.tytul,
       fo.nazwa AS format,
       n.numer_inwentarzowy,
       o.imie || ' ' || o.nazwisko AS klient,
       a.ulica, a.nr_domu, a.kod_pocztowy, a.miasto
FROM wypozyczenie w
JOIN nosnik n      ON n.id_nosnik = w.id_nosnik
JOIN film f        ON f.id_film = n.id_film
JOIN format fo     ON fo.id_format = n.id_format
JOIN uzytkownik u  ON u.id_uzytkownik = w.id_uzytkownik
JOIN osoba o       ON o.id_osoba = u.id_osoba
LEFT JOIN adres a  ON a.id_adres = w.id_adres
WHERE w.status = 'w_przygotowaniu';

-- Zalegle zwroty
CREATE VIEW v_zalegle_zwroty AS
SELECT w.id_wypozyczenie,
       f.tytul,
       n.numer_inwentarzowy,
       o.imie || ' ' || o.nazwisko AS klient,
       u.email, u.telefon,
       w.termin_zwrotu,
       CURRENT_DATE - w.termin_zwrotu AS dni_zwloki,
       (CURRENT_DATE - w.termin_zwrotu) * fo.stawka_kary_za_dobe AS kara_biezaca
FROM wypozyczenie w
JOIN nosnik n      ON n.id_nosnik = w.id_nosnik
JOIN film f        ON f.id_film = n.id_film
JOIN format fo     ON fo.id_format = n.id_format
JOIN uzytkownik u  ON u.id_uzytkownik = w.id_uzytkownik
JOIN osoba o       ON o.id_osoba = u.id_osoba
WHERE w.status IN ('dostarczono', 'odebrano')
  AND w.termin_zwrotu < CURRENT_DATE;

-- sprzedaz: miesiac x kanal x metoda platnosci (tylko platnosci skuteczne, bez zwroconych)
CREATE VIEW v_sprzedaz_miesieczna AS
SELECT date_trunc('month', p.data_platnosci)::date AS miesiac,
       p.kanal,
       p.metoda,
       COUNT(*)      AS liczba_platnosci,
       SUM(p.kwota)  AS suma
FROM platnosc p
WHERE p.status = 'zrealizowana'
GROUP BY date_trunc('month', p.data_platnosci), p.kanal, p.metoda
HAVING SUM(p.kwota) > 0
ORDER BY miesiac DESC, p.kanal, p.metoda;

-- dostepnosc filmow w podziale na formaty
CREATE VIEW v_dostepnosc_filmow AS
SELECT f.id_film,
       f.tytul,
       fo.id_format,
       fo.nazwa AS format,
       fo.cena_za_dobe,
       COUNT(n.id_nosnik) AS liczba_egzemplarzy,
       COUNT(n.id_nosnik) FILTER (WHERE n.status = 'dostepny') AS dostepne
FROM film f
JOIN nosnik n  ON n.id_film = f.id_film AND n.is_active
JOIN format fo ON fo.id_format = n.id_format
WHERE f.is_active
GROUP BY f.id_film, f.tytul, fo.id_format, fo.nazwa, fo.cena_za_dobe;

-- Kolejka rezerwacji z pozycja klienta
CREATE VIEW v_kolejka_rezerwacji AS
SELECT r.id_rezerwacja,
       r.id_film,
       r.id_uzytkownik,
       r.id_format,
       r.data_rezerwacji,
       ROW_NUMBER() OVER (PARTITION BY r.id_film ORDER BY r.data_rezerwacji) AS pozycja
FROM rezerwacja r
WHERE r.status = 'oczekujaca';

-- cykliczne naliczanie kar (raz dziennie)
-- Kary oplacone lub umorzone nie sa zmieniane.
CREATE OR REPLACE PROCEDURE sp_nalicz_kary()
LANGUAGE plpgsql
AS $$
BEGIN
    INSERT INTO kara (id_wypozyczenie, liczba_dni_zwloki, kwota, status)
    SELECT w.id_wypozyczenie,
           CURRENT_DATE - w.termin_zwrotu,
           (CURRENT_DATE - w.termin_zwrotu) * f.stawka_kary_za_dobe,
           'naliczona'
    FROM wypozyczenie w
    JOIN nosnik n ON n.id_nosnik = w.id_nosnik
    JOIN format f ON f.id_format = n.id_format
    WHERE w.status IN ('dostarczono', 'odebrano')
      AND w.termin_zwrotu < CURRENT_DATE
    ON CONFLICT (id_wypozyczenie) DO UPDATE
        SET liczba_dni_zwloki = EXCLUDED.liczba_dni_zwloki,
            kwota             = EXCLUDED.kwota
        WHERE kara.status = 'naliczona';
END;
$$;