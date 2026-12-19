# Magazynier — notatka techniczna

## Aktualizacja: zdjęcia z telefonu

- `POST /shoes/<id>/photos/upload` (multipart, pole `photos`, `accept="image/*"`;
  `app-ui.js` wysyła formularz od razu po wyborze plików). `app/photo_upload.py`:
  każdy plik strumieniowo do `.upload-*.tmp` w folderze buta (limit 40 MB/plik,
  30 plików), `Image.open` + `verify()` — tylko JPEG/PNG/WEBP; dopiero gdy wszystkie
  są dobre, publikacja `RRRRMMDD_GGMMSS[_n].<ext>` przez `os.link` (bez nadpisywania),
  inaczej żaden plik nie zostaje. Pozostałości `.upload-*.tmp` starsze niż godzina
  są sprzątane przy kolejnym wysłaniu.
- Folder: `shoe_photo_folder()` albo nowy `expected_shoe_dir()`; potem zwykłe
  `sync_shoe_photos(..., compression)` i `report_sync()` pod tą samą blokadą
  kompresji, więc nowe JPG/PNG od razu idą do WebP.
- `MAX_CONTENT_LENGTH` = 300 MB dla całej aplikacji; 413 ma własny komunikat.
- Testy: `tests/test_photo_upload.py`.

## Aktualizacja: naklejki z kodem QR i usunięcie kont Vinted

- `app/labels.py` + szablon `labels_print.html` (samodzielna strona, bez `base.html`):
  `@page { size: 100mm 150mm; margin: 0 }`, jedna `.page` na stronę (naklejki na pudełka w siatce
  3×5 po 33×30 mm, `LABELS_PER_SHEET` = 15; naklejka na karton sama), ostatnia bez
  `break-after`, żeby drukarka termiczna nie wysuwała pustej etykiety. Kody QR robi
  `segno` (SVG w treści strony, korekcja błędów M). Rozmiar numeru liczony w mm
  z długości kodu (`text_size()`), żeby zawsze mieścił się w jednej linii.
- Trasy: `GET /k/<kod>` (skan: but → dokładnie, potem bez wielkości liter; paleta;
  nieistniejący numer z przedrostkiem dokładnie jednej palety → `pallet_detail?nowy=`
  z wpisanym ID; inaczej strona główna), `POST /pallets/<id>/labels` (walidacja
  `label_start`/`label_count` 1–100, zapis `pallets.labels_printed_to`, przekierowanie
  PRG na `GET /pallets/<id>/labels/print?od=&ile=`), `GET /pallets/<id>/labels/karton`,
  `GET /shoes/<id>/label`. Strony wydruku nie zmieniają danych; `?podglad=1`
  wyłącza automatyczne `window.print()`.
- `pallets.labels_printed_to` (INTEGER, NULL) dodaje `init_database()` w starszych
  bazach. Zmienia go tylko zakres z przedrostkiem palety (`pallet_prefix()`, ta sama
  reguła co podpowiedź ID buta) i tylko w górę. `next_label_start()` bierze większy
  z najwyższego numeru buta i ostatniej naklejki.
- Adres w kodach: `LABEL_ADDRESS` → `MAGAZYNIER_LABEL_ADDRESS` → `[labels] address`
  (`init_labels()`, musi zaczynać się od `http(s)://`, zły adres zatrzymuje start).
  Bez ustawienia: adres z żądania, a dla `localhost`/`127.0.0.1` adres IPv4 komputera
  w sieci (`lan_ip()`: `connect()` gniazda UDP tylko wybiera trasę, nic nie wysyła).
  Gdy go nie ma, strona wydruku ostrzega, że telefon nie otworzy kodu.
- `remove_vinted_accounts()` w `init_database()` usuwa pozostałości dawnej funkcji kont
  Vinted (tabela `vinted_accounts`, kolumna `shoes.vinted_account_id`) po kopii
  startowej, która je zachowuje.
- Testy: `tests/test_labels.py`, `test_foundation.test_unused_vinted_accounts_...`.

## Aktualizacja: kompresja zdjęć przy synchronizacji

- `app/photo_compress.py`, włączane folderem pełnych wersji: `PHOTO_ORIGINALS_DIR`
  → `MAGAZYNIER_ORIGINALS_DIR` → `[photos] originals` w `magazynier.ini`
  (`backup.local_setting()`). Ścieżka musi być absolutna i rozłączna z `DATA_ROOT`;
  zła wartość zatrzymuje `create_app()` przed otwarciem bazy. Bez ustawienia
  `photo_compression()` daje `None` i synchronizacja działa jak dawniej.
- Trasy synchronizacji (but, paleta) trzymają przez całe żądanie jedną blokadę
  procesu (Waitress ma 8 wątków). `sync_shoe_photos(..., compression)` najpierw
  wywołuje `compress_folder()`, potem przepina wiersze `ShoePhoto` o tej samej
  ścieżce (dowolny but, `\` lub inna wielkość liter) na WebP przez `UPDATE` —
  `id` i `sort_order` zostają. `report_sync()` po commicie usuwa pełne pliki
  (`remove_sources()`, tylko przy niezmienionym rozmiarze i mtime) i dokleja opis.
- Kolejność dla pliku: `tools.photo_migrate.encode()` do `.kompresja-*.tmp` w folderze
  buta (ta sama polityka co partie offline) → kopia do `<folder>/<ścieżka względna>`
  z SHA-256 liczonym przy kopiowaniu i ponownie po publikacji (hard link bez
  nadpisywania, inny plik → `-2`) → kontrola, że źródło się nie zmieniło →
  publikacja `<stem>.m82-<sha256 ścieżki>.webp` → wiersz w `kompresja.jsonl`.
- Odporność: plik z bliźniaczym WebP (`has_webp_twin()`) nie jest podpinany przez
  synchronizację, nawet gdy kompresja jest wyłączona; kolejna synchronizacja
  przyjmuje istniejący WebP (po dekodowaniu), dopina kopię i kończy. Uszkodzone /
  niezmniejszone pliki są zapamiętywane w pamięci procesu (ścieżka, rozmiar, mtime).
  Limit `PHOTO_COMPRESS_SECONDS` (45 s) — reszta zostaje podpięta w pełnej wersji.
  Rezerwa 1 GiB wolnego miejsca na obu dyskach; brak folderu lub miejsca → komunikat
  `info` i zero zmian w plikach.
- Testy: `tests/test_photo_compress.py` (12 przypadków na syntetycznych obrazach).

## Aktualizacja: porządki i stabilność

- Usuwanie zdjęcia: `POST /shoes/<shoe_id>/photos/<photo_id>/delete` (zastępuje
  nieużywaną trasę `/shoe-photos/<id>/delete`, która nie miała przycisku). Plik z
  folderu, który czyta synchronizacja (`shoe_photo_folder()`), trafia do
  `KOSZ_ZDJEC/<ta sama ścieżka względna>` przez `os.rename` bez nadpisywania
  (`-2`, `-3`… przy kolizji). Najpierw commit w bazie, potem przeniesienie: gdy
  przeniesienie się nie uda, plik zostaje w folderze i wraca przy synchronizacji.
  Plik spoza folderu buta jest tylko odpinany; plik współdzielony z innym butem
  daje 422 bez zmian. `KOSZ_ZDJEC/` leży poza `PALETY/`, więc `/media` go nie serwuje.
- `app/owner.py`: `python -m app.owner init-owner|reset-owner-password` buduje
  minimalną aplikację Flask tylko ze ścieżkami i otwiera wyłącznie `.auth.sqlite3`
  (`ensure_auth_storage()`), bez blokady `.photo-offline.lock`, bazy i zdjęć —
  działa przy włączonej aplikacji. Polecenia `flask ... init-owner` zostały dla
  zgodności i współdzielą `run_owner_command()`. `AUTH_DATABASE_PATH` ustawia
  teraz `configure_paths()`.
- Baza: indeksy `ix_shoes_pallet_id` i `ix_shoe_photos_shoe_id`; starsze bazy
  dostają je w `add_missing_indexes()` (create_all pomija istniejące tabele).
  Każde połączenie SQLAlchemy włącza `PRAGMA foreign_keys=ON`. Para
  (`shoe_id`, `file_path`) celowo nie jest unikalna: `tools/photo_migrate.py`
  zachowuje osobne wiersze z różnym zapisem tego samego pliku (`/` i `\`,
  wielkość liter), które po konwersji mają identyczną ścieżkę. Duplikaty blokują
  formularz dodawania ścieżki i logika synchronizacji.
- Kopie: startowa kopia powstaje przed `init_database()`, czyli przed zmianą
  schematu. Bez pliku bazy (nowa instalacja) kopia jest pomijana; pierwsza
  powstaje po pierwszym zapisie. Każda kopia odświeża też `auth-latest.sqlite3`
  (online backup API, `os.replace`); rotacja jej nie dotyczy.
- `python -m app.main` serwuje przez Waitress (8 wątków, port 5000); bez pakietu
  awaryjnie startuje `app.run()`.
- `app/formatting.py`: filtry Jinja `pln` („1 250,50”, twarda spacja, zaokrąglenie
  połówkowe w górę przez Decimal) i `decimal_comma`. Wartości pól formularzy
  i atrybuty ARIA z liczbami zostają w zapisie z kropką.
- Inspektor: powiązania zdjęć po 200 na stronę (`photos_page`), wyszukiwanie po
  stronie serwera (`photos_q`: wszystkie słowa w ścieżce albo ID buta). Palety
  i buty pozostają pełne, z filtrem w przeglądarce.
- Testy: `tests/test_formatting.py` oraz nowe przypadki w `test_validation_media.py`,
  `test_auth.py`, `test_foundation.py`, `test_backup.py` i `test_material_ui.py`.

## Aktualizacja: bezpieczna sprzedaż, podglądy zdjęć, CSRF i kopie bazy

- `toggle_shoe_status()` wymaga pola `target_status` (`sold` lub `available`).
  Gdy but ma już docelowy status, nic się nie zmienia i pojawia się komunikat
  `info`. Brak lub błędna wartość daje 422 bez zapisu. Wcześniej drugi POST
  (podwójne kliknięcie, stara karta) cofał sprzedaż i kasował cenę oraz datę.
  `form_handler()` przyjmuje kategorię komunikatu z `g.flash_category`.
- `app-ui.js` blokuje ponowne wysłanie formularzy POST bez potwierdzenia, dopóki
  trwa pierwsze żądanie (odblokowanie po 8 s lub przy powrocie przez bfcache).
- `media_file()` przyjmuje `size=s|m`: `thumbnail_for()` tworzy WebP przez Pillow
  (szybkie dekodowanie JPEG przez `draft()`, orientacja EXIF, bez metadanych, bez
  powiększania) w `.thumb_cache/v1/`, z kluczem zależnym od ścieżki, mtime i rozmiaru.
  Błąd dekodowania lub zbyt duży obraz zwraca oryginał. Szablony używają
  `media_url()`, który dodaje do podglądów wersję pliku `v`.
- Polityka cache: wersjonowany URL — `private, max-age=31536000, immutable`;
  oryginał bez wersji — `private, no-cache` z rewalidacją ETag; błędy mediów
  i wszystkie strony — `no-store`. Zmiana jest w `privacy_headers()`.
- `WTF_CSRF_TIME_LIMIT=None`: token jest związany z podpisaną, odwoływalną sesją,
  więc nie wygasa po godzinie. Wylogowanie i ponowne logowanie unieważniają stare tokeny.
- `app/backup.py`: kopia przez SQLite backup API z połączenia tylko do odczytu,
  `integrity_check`, fsync i publikacja pod nową nazwą
  `inventory-RRRRMMDD-GGMMSS-<powód>.db`. Kopie startowe i automatyczne
  identyczne z najnowszą nie są dublowane. Automatyczna kopia po udanym POST
  uruchamia się po wysłaniu odpowiedzi (`call_on_close`), najwyżej raz na
  `BACKUP_INTERVAL_SECONDS`. `delete_pallet()` przerywa usuwanie, gdy kopia się nie uda.
- Folder kopii: `BACKUP_DIR` z konfiguracji aplikacji, potem zmienna
  `MAGAZYNIER_BACKUP_DIR`, potem sekcja `[backup] folder` w lokalnym
  `magazynier.ini` (configparser bez interpolacji, UTF-8 z BOM lub bez), na końcu
  `backups/`. Błędny plik ustawień przerywa start.
- Rotacja usuwa wyłącznie pliki pasujące do wzorca nazwy. Niedostępny folder
  kopii nie blokuje startu: błąd trafia do logu i Inspektora (tylko odczyt).
- Testy: `tests/test_media_cache.py`, `tests/test_backup.py` oraz nowe przypadki
  w `test_validation_media.py` i `test_auth.py`; wszystkie na danych tymczasowych.

## Aktualizacja: wyszukiwanie wszystkich słów

- Wspólny pomocnik [all_terms_filters()](app/main.py:42) rozdziela tekst po białych
  znakach, usuwa identyczne powtórzenia i tworzy koniunkcję warunków: każde słowo
  musi wystąpić w co najmniej jednym z dotychczasowych pól danej trasy.
- Dopasowania pozostają fragmentowe, z dotychczasową obsługą wielkości liter,
  bez dodatkowej normalizacji Unicode. Procent, podkreślenie oraz wybrany znak
  ucieczki (wykrzyknik) są escapowane; wartości przekazuje SQLAlchemy jako
  parametry, bez interpolacji surowego SQL.
- Bez zmian schematu, limitu globalnego 100, kolejności, zakresu palety/statusu,
  okresu analityki, nawigacji i ładowania zdjęć. Puste zapytanie zachowuje dotychczasowe
  działanie: brak wyników globalnych, pełna lista w palecie z filtrem statusu.
- [Testy wyszukiwania](tests/test_search.py) używają wyłącznie tymczasowej bazy
  i danych syntetycznych; testy Edge obejmują formularze i zachowanie nawigacji.
- Zdjęcia, rzeczywista baza, sekrety i prywatne artefakty audytu nie są częścią zmiany.

## Aktualizacja: analityka — część 2

- W odpowiedzi na potrzebę użytkownika ranking jest ponownie globalny cenowo,
  a wybrany okres steruje wskaźnikami, zakresem cen i wykresem, nie rankingiem.
  Usunięto backend i UI najstarszych produktów oraz palet wymagających uwagi.
- `build_sales_chart()` grupuje dane po zapisanej sale_date i uzupełnia przerwy
  zerami. Dla Całości wylicza miesięczne lub wielomiesięczne przedziały, maksymalnie
  36; nie obcina starszych sprzedaży. Brakujące daty mają osobną sumę poza wykresem.
- `sales_chart.html` renderuje słupki i szczegóły jako HTML/CSS. Każdy słupek
  ma pełną etykietę dostępności. Natywna tabela działa bez JavaScriptu;
  app-ui.js jedynie aktualizuje tekst przy wskazaniu/dotknięciu i fokusie.
- Kwoty agregowane są przez Decimal; wysokość wizualna jest normalizowana do
  maksimum w wybranym zakresie. Zero ma neutralny znacznik, nie dodatni przychód.
- Testy obejmują zgodność sum wykresu z KPI, uzgodnienie sprzedaży bez dat,
  luki kalendarzowe, długą historię, globalny ranking i mobilne przewijanie.
- Nie zmieniono danych, schematu bazy, uwierzytelniania ani formularzy sprzedaży.

## Aktualizacja: analityka — część 1

- `app/analytics.py` wydziela obliczenia do funkcji niezależnych od Flask i bazy.
  SalesPeriod określa jawne przedziały; dzisiejszy widok i Całość nie porównują
  się z poprzednim okresem. Miesiąc porównuje analogiczny zakres, z obsługą
  krótszego lutego, roku przestępnego i zmiany roku. Okna 7-dniowe nie nachodzą.
- `valid_sale_price()` odrzuca brak ceny, liczby niefinitywne i ujemne, zachowując
  poprawne zero. Przychód, średnia, mediana i różnice są liczone przez Decimal.
- `build_sales_analytics()` zwraca wspólne wskaźniki, porównanie, ranking i informacje
  o jakości danych. Zakresy dat używają wyłącznie sale_date, nigdy created_at.
- `home()` używa jednej daty lokalnej dla wszystkich obliczeń. Sidebar nadal jest
  jawnie podpisanym podsumowaniem bieżącego miesiąca; magazyn i koszty pozostają
  stanem całkowitym, nie są ograniczane filtrem sprzedaży.
- `sales_summary.html` zawiera cztery wskaźniki we wspólnej karcie i linki GET do
  okresów. Działa bez JavaScriptu. Wybór okresu jest zachowywany podczas szukania,
  a zakres cen odpowiada temu samemu okresowi co wskaźniki. Ranking w części 2
  został zgodnie z życzeniem użytkownika przywrócony do całej historii.
- `tests/test_analytics.py` sprawdza granice okresów, brakujące dane, ceny zero,
  arytmetykę groszową, ranking, opóźnione wpisywanie i integrację widoku.
- Nie zmieniono schematu bazy, danych, logowania ani reguł wyszukiwania. Wykres
  oraz nowe grafiki pozostają kolejnymi, osobno testowanymi częściami.

## Aktualizacja: konto właściciela, sesje i CSRF

- `app/auth.py` rejestruje osobny Blueprint, lokalne polecenia init-owner oraz
  reset-owner-password i kontrolę dostępu przed ochroną CSRF.
- Dane uwierzytelniania są w oddzielnym `.auth.sqlite3`, bez migracji tabel magazynu.
  Hasło ma skrót scrypt z Werkzeug. Losowy token sesji trafia do podpisanego
  ciasteczka Flask; baza przechowuje tylko SHA-256 tokenu i termin ważności.
- Każde prywatne żądanie sprawdza sesję w bazie. Wylogowanie usuwa bieżący token;
  reset hasła usuwa wszystkie tokeny. Ponowne użycie starego ciasteczka nie loguje.
- Ogranicznik logowania rezerwuje próbę w transakcji BEGIN IMMEDIATE przed
  weryfikacją hasła. Liczniki IP i globalny są współdzielone i trwałe. Liczą się
  również poprawne próby. Nie ufamy nagłówkom proxy bez jawnej konfiguracji.
- Flask-WTF CSRFProtect obejmuje wszystkie operacje POST, również logowanie
  i wylogowanie. Szablony mają jawne ukryte pola csrf_token. Formularz dialogu
  z method=dialog nie wysyła żądania HTTP i nie wymaga tego pola.
- Normalny start ma debug=False. Prywatne odpowiedzi mają no-store, a wszystkie
  odpowiedzi nosniff, X-Frame-Options DENY i Referrer-Policy same-origin.
- Starsze testy modułowe jawnie wyłączają auth i CSRF tylko na tymczasowych danych.
  Nowy zestaw test_auth.py oraz testy Edge działają z rzeczywistą ochroną. Próba
  wyłączenia auth lub CSRF w zwykłej konfiguracji jest odrzucana.
- Brak konta blokuje magazyn; nie ma publicznej rejestracji ani domyślnego hasła.
  CLI tworzy i resetuje konto z ukrytym, dwukrotnym wprowadzeniem hasła.
- Zwykłe HTTP nie szyfruje transportu: nadal używamy wyłącznie zaufanego LAN.
  Backup oraz serwer Waitress pozostają kolejnymi etapami, nie częścią tej zmiany.

## Korekta: kontrast, szerokie ekrany i duże zdjęcia

- Powierzchnie mają wyraźniejsze poziomy i obramowania, a limit kontenera wynosi
  1760 px. Desktopowy panel boczny wykorzystuje istniejące dane z widoku głównego
  bez dodatkowych zapytań do bazy; na małych ekranach podsumowanie nie jest dublowane.
- Odtworzono błąd lightboxa na obrazie 3000×4000: procentowe ograniczenie wysokości
  wewnątrz siatki nie ograniczało poprawnie rozmiaru obrazu i duży kadr był ucinany.
- `fitImage()` oblicza skalę jako minimum dostępnej szerokości / naturalnej
  szerokości, dostępnej wysokości / naturalnej wysokości oraz 1. Wymiary ustawiane
  są po załadowaniu obrazu i aktualizowane przez ResizeObserver oraz resize.
- Test Playwright kontroluje zgodność źródła miniatury i podglądu, naturalne
  wymiary, granice obrazu względem sceny, proporcje, brak powiększania małych plików
  i ponowne dopasowanie przy zmianie okna. Kontrole układu obejmują też 1920 i 2560 px.

## Aktualizacja: Material 3 — trzecia partia wizualna

- Galeria i potwierdzenia wykorzystują natywne elementy `dialog` i `showModal()`:
  przeglądarka zapewnia warstwę modalną oraz nieaktywne tło. Escape anuluje operację.
- Potwierdzenie zapamiętuje formularz i przycisk wysyłający. Dopiero akceptacja
  wywołuje `requestSubmit()`; jednorazowa zgoda zapobiega ponownemu otwarciu dialogu,
  a blokada ponownego wysłania jest resetowana po powrocie przez bfcache.
- Komunikaty z nazwami są wstawiane przez `textContent`, nie `innerHTML`.
- Lightbox ma stan wczytywania i błędu, ponowienie, licznik, nawigację cykliczną
  oraz wykrywanie poziomego gestu dotykowego. Zamknięcie przywraca fokus.
- Inspektor pozostaje widokiem odczytowym. Filtrowanie ukrywa tylko wiersze DOM;
  nie jest audytem integralności bazy ani sprawdzaniem obecności zdjęć na dysku.
- Testy Playwright sprawdzają akceptację i anulowanie z kontrolą liczby POST,
  modalność, rozmiary dialogów, pojedyncze i wielokrotne zdjęcia, błąd obrazu,
  ponowienie, symulowany gest oraz filtrowanie inspektora.
- Sam redesign nie wprowadzał logowania; wdrożono je później w partii opisanej powyżej.

## Aktualizacja: Material 3 — druga partia wizualna

- Przebudowano szablony palety i produktu bez zmian tras POST ani modeli bazy.
  Natywne sekcje `details` ograniczają liczbę stale otwartych formularzy.
- Przy HTTP 422 serwer otwiera tylko sekcję odpowiadającą ścieżce błędnego POST:
  notatki, koszt, dodawanie produktu, edycja danych, edycja sprzedaży lub zdjęcia.
- Lista butów usuwa techniczne ID z głównego widoku. Natywny lazy loading zdjęć
  zastępuje dodatkowy kod IntersectionObserver. Ścieżki mediów buduje `url_for()`.
- Galeria i sprzedaż mają osobne kolumny na komputerze; na małym ekranie panel
  sprzedaży poprzedza galerię. Usuwanie produktu pozostaje dostępne w zwijanej
  sekcji na obu typach urządzeń, z dotychczasowym potwierdzeniem.
- `app/static/app-ui.js` współdzieli obsługę formularzy, klikalnych wierszy
  i lightboxa. Zdarzenia klawiatury z linków i przycisków wewnątrz wiersza nie
  uruchamiają dodatkowego przejścia. Zamknięcie lightboxa przywraca fokus miniaturze.
- Testy rozszerzono o właściwy stan sekcji po błędach, mobilną sprzedaż,
  filtrowanie, potwierdzenia usuwania i przywracania dostępności oraz fokus galerii.

## Aktualizacja: Material 3 — pierwsza partia wizualna

- Arkusz `app/static/styles.css` zastąpiono spójnym zestawem tokenów kolorów,
  powierzchni, kształtów i stanów interakcji. Nie jest to warstwa nadpisująca
  stary styl ani integracja z zewnętrznym frameworkiem.
- `app/templates/components.html` udostępnia makro lokalnych ikon SVG. Bazowy
  layout zawiera link pominięcia nawigacji oraz czytelny fokus klawiatury.
- Strona główna ma natywny zwijany formularz, automatycznie otwierany przez
  serwer przy błędzie walidacji. JavaScript jedynie usprawnia otwieranie i fokus.
- Na małych ekranach lista palet przechodzi z tabeli w karty. Role i tekst
  dostępności paska zwrotu uwzględniają wyniki powyżej 100%.
- `tests/test_material_ui.py` dodaje kontrolę otwierania formularza, lokalnych
  zasobów i wybranych par kontrastu WCAG AA. `tests/browser_smoke.py` to osobny,
  opcjonalny zestaw Playwright/Edge do testowania rzeczywistego układu i JavaScriptu.
- Zmiana nie modyfikuje bazy ani logiki sprzedaży. Układ palety, karty buta
  i rozbudowane interakcje będą porządkowane w kolejnych partiach wizualnych.

## Aktualizacja: partia 2 — formularze i dostęp do plików

- `app/validation.py` zawiera parsery tekstów, dat, kwot i identyfikatorów oraz
  dekorator `form_handler()`. Błędy walidacji zwracają ponownie właściwy widok
  z HTTP 422 i danymi z bieżącego żądania. Formularz nie jest zapisywany w sesji.
- Dekorator sprawdza istnienie rodzica, obsługuje konflikty integralności bazy,
  błędy plików i nieudane zapisy do bazy. Kontekst sesji wycofuje transakcje.
- `form_value()` uzupełnia tylko pola formularza, który nie przeszedł walidacji.
  Potwierdzenia poprawnych operacji korzystają z mechanizmu Flask flash.
- `configure_session()` w `app/config.py` generuje trwały losowy klucz podpisu
  w ignorowanym pliku `.session-key`. To fundament komunikatów, nie logowanie.
- `app/media.py` sprawdza ścieżkę po rozwiązaniu dowiązań, rozszerzenie obrazu,
  dozwolony katalog i (dla starego układu katalogów) powiązanie z rekordem buta.
  Sam prefiks tekstowy ścieżki nie jest już kryterium bezpieczeństwa.
- Potwierdzenia usunięcia używają atrybutu danych zamiast wklejania nazw do kodu
  JavaScript. Dane z nazw zawierających cudzysłowy nie są wykonywane jako skrypt.
- Synchronizacja zdjęć raportuje wynik i pozostaje niedestrukcyjna dla plików.
- Testy regresji i bezpieczeństwa dodano w `tests/test_validation_media.py`.

## Aktualizacja: partia 1 — konfiguracja i izolacja danych

- Fabryka `create_app(config=None)` w `app/__init__.py` tworzy niezależne instancje
  Flask. Nie istnieje już globalna instancja Flask dostępna jako `app.main.app`
  przy imporcie; narzędzia integracyjne powinny korzystać z `app:create_app`.
- `app/main.py` rejestruje widoki w Blueprint `inventory`; adresy HTTP nie zmieniły
  się, natomiast nazwy endpointów mają prefiks `inventory.`.
- `app/config.py` ustala katalog danych względem projektu, niezależnie od katalogu
  terminala. `DATA_ROOT` określa wspólny katalog bazy i zdjęć.
- `init_database(app)` tworzy silnik i fabrykę sesji dla konkretnej aplikacji.
  Tabele i brakujące kolumny sprzedaży są inicjalizowane przy tworzeniu aplikacji,
  nie podczas importowania modułów. Dotychczasowe dane nie są przenoszone.
- `get_session()` korzysta z kontekstu aktywnej aplikacji i wycofuje transakcję
  po wyjątku. Silniki dwóch instancji nie współdzielą konfiguracji.
- Testy w `tests/test_foundation.py` używają tylko tymczasowych danych. Tryb
  `TESTING` nie pozwala wybrać domyślnego katalogu rzeczywistego magazynu.
- Backup pozostaje do kolejnej partii. Poniższy opis ogólny
  miejscami pokazuje wcześniejszą organizację kodu; aktualizacje opisano powyżej.

## 1. Architektura

Magazynier jest lokalną aplikacją webową renderowaną po stronie serwera. Przeglądarka wysyła żądanie HTTP do Flask, backend odczytuje lub zapisuje dane przez SQLAlchemy, a Jinja2 generuje gotowy HTML.

Projekt nie ma osobnego frontendu React/Vue ani publicznego API. Interfejs wykorzystuje HTML, CSS i niewielkie skrypty JavaScript.

Główne technologie:

- Python i Flask — backend oraz routing,
- SQLAlchemy — ORM i zapytania do bazy,
- SQLite — lokalna baza danych,
- Jinja2 — szablony HTML,
- HTML/CSS/vanilla JavaScript — interfejs i interakcje.

## 2. Struktura projektu

```text
app/
  __init__.py      # create_app(): ścieżki, blokada, sesja, kopie, baza, logowanie
  main.py          # Blueprint "inventory": trasy, formularze, synchronizacja zdjęć
  auth.py          # konto właściciela, sesje, limity logowania, CSRF
  owner.py         # polecenia konta działające przy włączonej aplikacji
  analytics.py     # obliczenia sprzedaży i wykresu (Decimal)
  backup.py        # kopie zapasowe bazy i ich rotacja
  media.py         # bezpieczne ścieżki zdjęć i podglądy WebP
  photo_compress.py # kompresja nowych zdjęć przy synchronizacji
  labels.py # naklejki z kodem QR do druku
  formatting.py    # polski zapis kwot i liczb
  validation.py    # walidacja i form_handler()
  config.py        # ścieżki danych i klucz sesji
  database.py      # silnik SQLite, migracje zgodności, get_session()
  models.py        # Pallet, Shoe, ShoePhoto
  static/          # styles.css, app-ui.js, favicon.svg
  templates/       # szablony Jinja2
tools/             # narzędzia offline: audyt, archiwum i migracja zdjęć
tests/             # unittest na danych tymczasowych, opcjonalnie Playwright
```

## 3. Uruchomienie aplikacji

Aplikację buduje fabryka `create_app()` w `app/__init__.py`. Uruchomienie:

```powershell
python -m app.main
```

Serwer Waitress działa pod `http://localhost:5000` (oraz pod adresem komputera
w sieci lokalnej). Bez pakietu `waitress` startuje awaryjnie serwer testowy Flaska.

## 4. Warstwa bazy danych

SQLite przechowuje dane w pliku `inventory.db` w katalogu danych (`DATA_ROOT`,
domyślnie katalog projektu). `init_database()` tworzy silnik dla tej ścieżki,
włącza na każdym połączeniu `PRAGMA foreign_keys=ON` i uzupełnia starsze bazy
o brakujące kolumny i indeksy.

Helper `get_session()` jest context managerem. Zapewnia zamknięcie sesji po obsłużeniu operacji:

```python
with get_session() as session:
    pallets = session.query(Pallet).all()
```

## 5. Modele i relacje

### Pallet

Reprezentuje paletę albo box. Przechowuje kod, datę dostawy, koszt zakupu, notatki i datę utworzenia.

Jedna paleta ma wiele butów:

```python
shoes = relationship(
    "Shoe",
    back_populates="pallet",
    cascade="all, delete-orphan",
)
```

Usunięcie palety usuwa przez ORM należące do niej buty.

### Shoe

Reprezentuje jedną parę butów. Najważniejsze pola to:

- `pallet_id` — identyfikator palety,
- `internal_id` — unikalne oznaczenie magazynowe,
- `name` i `description`,
- `status` — `available` lub `sold`,
- `sale_price` i `sale_date`,
- `created_at`.

But należy do jednej palety i może mieć wiele zdjęć.

### ShoePhoto

Przechowuje ścieżkę do pliku, a nie zawartość obrazu. Dzięki temu baza pozostaje mała. Pole `sort_order` kontroluje kolejność galerii.

Relacje tworzą układ:

```text
Pallet 1 ---- wiele Shoe 1 ---- wiele ShoePhoto
```

## 6. Kompatybilność schematu

Przy starcie `Base.metadata.create_all(bind=engine)` tworzy brakujące tabele. `init_database()` sprawdza przez `PRAGMA table_info(shoes)`, czy starsza baza ma pola sprzedaży, i w razie potrzeby dodaje je przez `ALTER TABLE`, a `add_missing_indexes()` dodaje indeksy, których `create_all()` nie tworzy w istniejących tabelach. Kopia startowa powstaje wcześniej, więc zawsze jest kopia sprzed takiej zmiany.

Wycofane funkcje nie są usuwane z istniejącej bazy destrukcyjnie. Stare, nieużywane kolumny lub tabele mogą pozostać w prywatnym pliku SQLite, ale ORM ich nie mapuje. Pozwala to zachować dane i uniknąć ryzyka uszkodzenia bazy.

W większym systemie ręczne poprawki schematu warto zastąpić migracjami Alembic.

## 7. Routing i formularze

Dekoratory Flask łączą adres i metodę HTTP z funkcją:

```python
@app.get("/")
def home():
    ...

@app.post("/pallets")
def create_pallet():
    ...
```

Przyjęta konwencja:

- `GET` pobiera i prezentuje dane,
- `POST` zmienia dane,
- po poprawnym `POST` aplikacja zwraca przekierowanie, co zapobiega ponownemu wysłaniu formularza po odświeżeniu.

## 8. Główne widoki

### Strona główna

Wyświetla palety, globalną wyszukiwarkę i dashboard. Wyszukiwanie obejmuje identyfikator buta, nazwę i kod palety. Dashboard agreguje sprzedaż, koszty, stan magazynu, statystyki cen, porównanie miesięcy oraz rekordy wymagające uwagi.

Agregacje powstają w SQLAlchemy przy użyciu m.in. `func.count`, `func.sum` i `case`. Mediana cen jest obliczana w Pythonie.

### Widok palety

Pozwala:

- edytować koszt i notatki,
- dodawać i filtrować buty,
- synchronizować zdjęcia,
- przejść do szczegółów buta,
- obserwować sprzedaż i stan zwrócenia kosztu.

### Widok buta

Pozwala edytować ID, nazwę, opis, status i dane sprzedaży. Domyślna data sprzedaży pochodzi z lokalnej daty systemu:

```python
datetime.now().astimezone().date()
```

Nie wymaga to zewnętrznej bazy stref czasowych na Windows.

## 9. Zdjęcia

Pliki są przechowywane poza bazą:

```text
PALETY/<KOD_PALETY>/<ID_BUTA>/zdjecie.jpg
```

Synchronizacja przegląda katalog buta i tworzy rekordy `ShoePhoto`. Trasa `/media/<path:rel_path>` udostępnia obraz, a `safe_media_path()` sprawdza, czy wynikowa ścieżka nadal znajduje się wewnątrz katalogu `PALETY` (albo jest zarejestrowanym starszym plikiem). To zabezpiecza przed path traversal. Usunięte w aplikacji zdjęcia trafiają do `KOSZ_ZDJEC/`, poza zasięgiem synchronizacji i `/media`. Przy skonfigurowanym folderze pełnych wersji synchronizacja zamienia nowe JPG/PNG na WebP, a pełny plik przenosi na inny dysk (`app/photo_compress.py`, opis na początku notatki).

Galeria szczegółów używa lightboxa w vanilla JavaScript. Kliknięcie miniatury otwiera obraz nad stroną. Podgląd można zamknąć przyciskiem, kliknięciem tła lub klawiszem Escape. CSS ogranicza obraz do rozmiaru okna i blokuje przewijanie strony w tle.

## 10. Szablony i JavaScript

`base.html` zawiera wspólny dokument, nagłówek i podpięcie arkusza stylów. Pozostałe strony dziedziczą po nim:

```jinja2
{% extends "base.html" %}
{% block content %}
  ...
{% endblock %}
```

Jinja2 obsługuje pętle, warunki i bezpieczne wstawianie wartości. JavaScript odpowiada między innymi za klikalne wiersze, lazy loading miniaturek i lightbox.

## 11. Bezpieczeństwo danych

`.gitignore` wyklucza:

- `inventory.db`,
- `PALETY/`,
- `.thumb_cache/`, `KOSZ_ZDJEC/`, `backups/` i `magazynier.ini`,
- `.env`,
- środowiska wirtualne i cache Pythona.

Kod nie zawiera prawdziwych haseł ani kluczy użytkownika. Aplikacja ma logowanie,
serwerowo unieważniane sesje i CSRF; prywatne dane dostępu powstają lokalnie.
Działa na serwerze Waitress i sama robi kopie bazy, ale nadal nie należy wystawiać
jej bezpośrednio do Internetu: brakuje skonfigurowanego szyfrowania transportu.

## 12. Wzorce, których można się nauczyć

- CRUD: tworzenie, odczyt, aktualizacja i usuwanie rekordów.
- ORM: praca na obiektach Python zamiast ręcznego SQL.
- Relacje one-to-many i kaskadowe usuwanie.
- Server-side rendering i wzorzec POST/Redirect/GET.
- Agregacje danych do dashboardu.
- Oddzielenie plików multimedialnych od rekordów bazy.
- Walidacja ścieżek plików.
- Responsywny interfejs bez frameworka JavaScript.

## 13. Możliwe dalsze ulepszenia

Zrobione wcześniej: logowanie i CSRF, testy automatyczne, automatyczne kopie bazy,
podglądy zdjęć, serwer Waitress. Kolejne kandydaty:

- kwoty w groszach (liczby całkowite) razem z zyskiem netto: prowizja, wysyłka, kanał,
- zdjęcia robione telefonem prosto na karcie buta i etykiety z kodem QR,
- rozmiar i marka jako osobne pola, wyszukiwanie bez polskich znaków,
- eksport sprzedaży do CSV lub Excela,
- kosz dla palet i butów oraz historia zmian statusów i cen,
- migracje Alembic zamiast ręcznych poprawek schematu,
- dostęp spoza domu przez szyfrowany tunel (np. Tailscale),
- automatyczne testy na GitHubie.
