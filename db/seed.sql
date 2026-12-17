-- Dane testowe - wypozyczalnia filmow
-- Daty sa wzgledne (CURRENT_DATE), wiec zalegle zwroty zawsze sa zalegle
-- Haslo wszystkich kont testowych: haslo123 (argon2id)

-- Dystrybutorzy
INSERT INTO dystrybutor (id_dystrybutor, nazwa) VALUES
 (1, 'Galapagos Films'),
 (2, 'Kino Dystrybucja Sp. z o.o.'),
 (3, 'Nowa Fala Video'),
 (4, 'Monolit Home Entertainment');

-- Gatunki
INSERT INTO gatunek (id_gatunek, nazwa) VALUES
 (1, 'Sci-Fi'), (2, 'Dramat'), (3, 'Thriller'), (4, 'Komedia'),
 (5, 'Kryminal'), (6, 'Przygodowy'), (7, 'Biograficzny');

-- Formaty i cennik
INSERT INTO format (id_format, nazwa, cena_za_dobe, stawka_kary_za_dobe) VALUES
 (1, 'DVD',     4.00, 1.50),
 (2, 'Blu-ray', 6.00, 2.50),
 (3, '4K UHD',  8.00, 3.00);

-- Osoby: 1-2 pracownicy, 3-6 klienci, 7-16 tworcy filmow
INSERT INTO osoba (id_osoba, imie, nazwisko) VALUES
 (1,  'Anna',      'Kowalska'),
 (2,  'Piotr',     'Nowak'),
 (3,  'Jan',       'Wisniewski'),
 (4,  'Maria',     'Zielinska'),
 (5,  'Tomasz',    'Lewandowski'),
 (6,  'Katarzyna', 'Wojcik'),
 (7,  'Christopher', 'Nolan'),
 (8,  'Quentin',   'Tarantino'),
 (9,  'Leonardo',  'DiCaprio'),
 (10, 'Brad',      'Pitt'),
 (11, 'Margot',    'Robbie'),
 (12, 'Cillian',   'Murphy'),
 (13, 'Denis',     'Villeneuve'),
 (14, 'Timothee',  'Chalamet'),
 (15, 'Zendaya',   'Coleman'),
 (16, 'Greta',     'Gerwig');

-- Filmy
INSERT INTO film (id_film, tytul, opis, rok_produkcji, id_dystrybutor) VALUES
 (1, 'Incepcja',        'Zlodziej wchodzi do snow, aby zasiac w cudzym umysle pomysl.', 2010, 1),
 (2, 'Pulp Fiction',    'Splecione historie gangsterow w Los Angeles.',                 1994, 2),
 (3, 'Oppenheimer',     'Biografia fizyka kierujacego projektem Manhattan.',            2023, 1),
 (4, 'Diuna',           'Mlody ksiaze przejmuje los rodu na pustynnej planecie.',       2021, 3),
 (5, 'Barbie',          'Lalka opuszcza Barbieland i odkrywa prawdziwy swiat.',         2023, 3),
 (6, 'Pewnego razu w Hollywood', 'Aktor i jego dubler w Hollywood lat 60.',             2019, 4);

INSERT INTO gatunek_film (id_film, id_gatunek) VALUES
 (1,1),(1,3),
 (2,5),(2,2),
 (3,7),(3,2),
 (4,1),(4,6),
 (5,4),(5,6),
 (6,4),(6,2);

INSERT INTO osoba_film (id_film, id_osoba, rola) VALUES
 (1, 7,  'rezyser'), (1, 9,  'aktor'),
 (2, 8,  'rezyser'),
 (3, 7,  'rezyser'), (3, 12, 'aktor'),
 (4, 13, 'rezyser'), (4, 14, 'aktor'), (4, 15, 'aktor'),
 (5, 16, 'rezyser'), (5, 11, 'aktor'),
 (6, 8,  'rezyser'), (6, 9,  'aktor'), (6, 10, 'aktor'), (6, 11, 'aktor');

-- Nosniki
INSERT INTO nosnik (id_nosnik, id_film, id_format, numer_inwentarzowy, stan_techniczny, status) VALUES
 (1,  1, 1, 'DVD-0001', 'dobry',        'dostepny'),
 (2,  1, 1, 'DVD-0002', 'dobry',        'wypozyczony'),
 (3,  1, 2, 'BR-0001',  'bardzo_dobry', 'dostepny'),
 (4,  2, 1, 'DVD-0003', 'zadowalajacy', 'wypozyczony'),   -- jedyny egzemplarz: film bez wolnych nosnikow
 (5,  3, 2, 'BR-0002',  'bardzo_dobry', 'dostepny'),
 (6,  3, 2, 'BR-0003',  'bardzo_dobry', 'wypozyczony'),
 (7,  3, 3, 'UHD-0001', 'bardzo_dobry', 'dostepny'),
 (8,  4, 2, 'BR-0004',  'dobry',        'wypozyczony'),
 (9,  4, 3, 'UHD-0002', 'bardzo_dobry', 'dostepny'),
 (10, 5, 1, 'DVD-0004', 'dobry',        'dostepny'),
 (11, 5, 2, 'BR-0005',  'bardzo_dobry', 'zarezerwowany'),
 (12, 6, 1, 'DVD-0005', 'uszkodzony',   'uszkodzony'),
 (13, 6, 2, 'BR-0006',  'bardzo_dobry', 'dostepny');

-- Uzytkownicy (id_uzytkownik = id_osoba dla 1-6), haslo: haslo123
INSERT INTO uzytkownik (id_uzytkownik, id_osoba, login, email, haslo_hash, telefon, rola) VALUES
 (1, 1, 'akowalska', 'anna.kowalska@wypozyczalnia.pl',  '$argon2id$v=19$m=65536,t=3,p=4$UQLfafWGIysf4/MpSgnGoA$TDmQkIfsLrmuMeqNInQ9RrNsIIk/86Q438UAJEjudWs', '600100200', 'pracownik'),
 (2, 2, 'pnowak',    'piotr.nowak@wypozyczalnia.pl',    '$argon2id$v=19$m=65536,t=3,p=4$UQLfafWGIysf4/MpSgnGoA$TDmQkIfsLrmuMeqNInQ9RrNsIIk/86Q438UAJEjudWs', '600100201', 'pracownik'),
 (3, 3, 'jwisniewski', 'jan.wisniewski@example.com',    '$argon2id$v=19$m=65536,t=3,p=4$UQLfafWGIysf4/MpSgnGoA$TDmQkIfsLrmuMeqNInQ9RrNsIIk/86Q438UAJEjudWs', '601200300', 'klient'),
 (4, 4, 'mzielinska',  'maria.zielinska@example.com',   '$argon2id$v=19$m=65536,t=3,p=4$UQLfafWGIysf4/MpSgnGoA$TDmQkIfsLrmuMeqNInQ9RrNsIIk/86Q438UAJEjudWs', '602300400', 'klient'),
 (5, 5, 'tlewandowski','tomasz.lewandowski@example.com','$argon2id$v=19$m=65536,t=3,p=4$UQLfafWGIysf4/MpSgnGoA$TDmQkIfsLrmuMeqNInQ9RrNsIIk/86Q438UAJEjudWs', NULL,        'klient'),
 (6, 6, 'kwojcik',     'katarzyna.wojcik@example.com',  '$argon2id$v=19$m=65536,t=3,p=4$UQLfafWGIysf4/MpSgnGoA$TDmQkIfsLrmuMeqNInQ9RrNsIIk/86Q438UAJEjudWs', '604500600', 'klient');

INSERT INTO adres (id_adres, id_uzytkownik, ulica, nr_domu, kod_pocztowy, miasto) VALUES
 (1, 3, 'Legnicka',     '10',  '50-001', 'Wroclaw'),
 (2, 4, 'Pilsudskiego', '5/2', '50-044', 'Wroclaw'),
 (3, 5, 'Florianska',   '12',  '31-021', 'Krakow'),
 (4, 6, 'Dluga',        '7',   '80-001', 'Gdansk');

-- Wypozyczenia
INSERT INTO wypozyczenie
 (id_wypozyczenie, id_uzytkownik, id_nosnik, id_adres, sposob_odbioru, sposob_platnosci, liczba_dni,
  data_wypozyczenia, termin_zwrotu, data_zwrotu, status,
  cena_za_dobe, koszt_wypozyczenia, koszt_dostawy)
VALUES
 -- zakonczone (historia, statystyki sprzedazy)
 (5, 3, 1,  NULL, 'punkt',  'na_miejscu',    7, CURRENT_DATE - 40, CURRENT_DATE - 33, CURRENT_DATE - 33, 'zwrocono', 4.00, 28.00, 0),
 (6, 4, 5,  NULL, 'punkt',  'na_miejscu',    5, CURRENT_DATE - 30, CURRENT_DATE - 25, CURRENT_DATE - 22, 'zwrocono', 6.00, 30.00, 0),  -- zwrot po terminie
 (7, 5, 7,  3,    'kurier', 'przy_odbiorze', 3, CURRENT_DATE - 20, CURRENT_DATE - 17, CURRENT_DATE - 17, 'zwrocono', 8.00, 24.00, 12.00),
 (8, 6, 10, NULL, 'punkt',  'na_miejscu',    3, CURRENT_DATE - 15, CURRENT_DATE - 12, CURRENT_DATE - 12, 'zwrocono', 4.00, 12.00, 0),
 -- aktywne: zalegle (kara naliczona dla w1, dla w4 jeszcze nie - do testu sp_nalicz_kary)
 (1, 3, 2,  NULL, 'punkt',  'na_miejscu',    7, CURRENT_DATE - 10, CURRENT_DATE - 3,  NULL, 'odebrano',        4.00, 28.00, 0),
 (4, 6, 8,  NULL, 'punkt',  'na_miejscu',    7, CURRENT_DATE - 12, CURRENT_DATE - 5,  NULL, 'odebrano',        6.00, 42.00, 0),
 -- aktywne: w terminie
 (2, 4, 4,  2,    'kurier', 'przy_odbiorze', 5, CURRENT_DATE - 2,  CURRENT_DATE + 3,  NULL, 'dostarczono',     4.00, 20.00, 12.00),
 -- nowe zamowienie do przygotowania (widok dla pracownika); termin zostanie ustalony przy wydaniu
 (3, 5, 6,  3,    'kurier', 'przy_odbiorze', 3, NULL,              NULL,              NULL, 'w_przygotowaniu', 6.00, 18.00, 12.00);

-- Kary
INSERT INTO kara (id_kara, id_wypozyczenie, liczba_dni_zwloki, kwota, status) VALUES
 (1, 1, 3, 4.50, 'naliczona'),   -- jan ma nieoplacona kare: nie moze wypozyczac
 (2, 6, 3, 7.50, 'oplacona');

-- Rezerwacje
INSERT INTO rezerwacja (id_rezerwacja, id_uzytkownik, id_film, id_format, id_nosnik, data_rezerwacji, data_przydzielenia, status) VALUES
 (1, 5, 2, 1,    NULL, CURRENT_TIMESTAMP - INTERVAL '1 day',   NULL,                                   'oczekujaca'),
 (2, 6, 2, NULL, NULL, CURRENT_TIMESTAMP - INTERVAL '12 hours', NULL,                                   'oczekujaca'),
 (3, 5, 5, 2,    11,   CURRENT_TIMESTAMP - INTERVAL '2 days',   CURRENT_TIMESTAMP - INTERVAL '2 hours', 'przydzielona'),  -- BR-0005 zarezerwowany, wygasa za 22 h
 (4, 4, 3, NULL, NULL, CURRENT_TIMESTAMP - INTERVAL '20 days', NULL,                                   'anulowana');

-- Platnosci na miejscu (przyjete przez pracownikow); punkt: przy odbiorze nosnika, kurier: pobranie
INSERT INTO platnosc (id_wypozyczenie, id_kara, id_pracownik, kanal, kwota, metoda, data_platnosci) VALUES
 (5,    NULL, 1, 'na_miejscu', 28.00, 'gotowka',       CURRENT_TIMESTAMP - INTERVAL '40 days'),
 (6,    NULL, 1, 'na_miejscu', 30.00, 'karta',         CURRENT_TIMESTAMP - INTERVAL '30 days'),
 (NULL, 2,    2, 'na_miejscu', 7.50,  'karta',         CURRENT_TIMESTAMP - INTERVAL '22 days'),
 (7,    NULL, 2, 'na_miejscu', 36.00, 'przy_odbiorze', CURRENT_TIMESTAMP - INTERVAL '20 days'),
 (8,    NULL, 1, 'na_miejscu', 12.00, 'gotowka',       CURRENT_TIMESTAMP - INTERVAL '15 days'),
 (1,    NULL, 1, 'na_miejscu', 28.00, 'gotowka',       CURRENT_TIMESTAMP - INTERVAL '10 days'),
 (4,    NULL, 2, 'na_miejscu', 42.00, 'karta',         CURRENT_TIMESTAMP - INTERVAL '12 days'),
 (2,    NULL, 2, 'na_miejscu', 32.00, 'przy_odbiorze', CURRENT_TIMESTAMP - INTERVAL '2 days');

-- Oceny
INSERT INTO ocena (id_uzytkownik, id_film, ocena, recenzja) VALUES
 (3, 1, 5, 'Swietny pomysl i muzyka.'),
 (4, 3, 4, 'Dlugi, ale warto.'),
 (5, 4, 5, NULL),
 (6, 5, 3, 'Przyjemna, lekka komedia.');

-- Synchronizacja sekwencji po wstawieniu jawnych identyfikatorow
SELECT setval(pg_get_serial_sequence('osoba',        'id_osoba'),        (SELECT MAX(id_osoba)        FROM osoba));
SELECT setval(pg_get_serial_sequence('gatunek',      'id_gatunek'),      (SELECT MAX(id_gatunek)      FROM gatunek));
SELECT setval(pg_get_serial_sequence('dystrybutor',  'id_dystrybutor'),  (SELECT MAX(id_dystrybutor)  FROM dystrybutor));
SELECT setval(pg_get_serial_sequence('film',         'id_film'),         (SELECT MAX(id_film)         FROM film));
SELECT setval(pg_get_serial_sequence('format',       'id_format'),       (SELECT MAX(id_format)       FROM format));
SELECT setval(pg_get_serial_sequence('nosnik',       'id_nosnik'),       (SELECT MAX(id_nosnik)       FROM nosnik));
SELECT setval(pg_get_serial_sequence('uzytkownik',   'id_uzytkownik'),   (SELECT MAX(id_uzytkownik)   FROM uzytkownik));
SELECT setval(pg_get_serial_sequence('adres',        'id_adres'),        (SELECT MAX(id_adres)        FROM adres));
SELECT setval(pg_get_serial_sequence('wypozyczenie', 'id_wypozyczenie'), (SELECT MAX(id_wypozyczenie) FROM wypozyczenie));
SELECT setval(pg_get_serial_sequence('rezerwacja',   'id_rezerwacja'),   (SELECT MAX(id_rezerwacja)   FROM rezerwacja));
SELECT setval(pg_get_serial_sequence('kara',         'id_kara'),         (SELECT MAX(id_kara)         FROM kara));