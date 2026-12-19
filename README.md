# Magazynier

Lokalna aplikacja webowa do zarządzania magazynem butów przechowywanych w paletach lub boxach. Projekt pozwala ewidencjonować palety, dodawać buty, oznaczać sprzedaż, synchronizować zdjęcia z katalogów na dysku i analizować wyniki na dashboardzie.
<img width="1107" height="815" alt="image" src="https://github.com/user-attachments/assets/51007f2b-141d-446b-8218-1a213f3734f7" />
<img width="1112" height="448" alt="image" src="https://github.com/user-attachments/assets/34d0f825-ffb5-4ea8-8d51-6795bef804fd" />

## Funkcje

- dodawanie i usuwanie palet,
- dodawanie i usuwanie butów w palecie,
- filtrowanie oraz wyszukiwanie butów po identyfikatorze lub nazwie,
- oznaczanie buta jako dostępny/sprzedany,
- zapisywanie ceny i daty sprzedaży,
- synchronizacja zdjęć z lokalnej struktury katalogów, z automatyczną kompresją
  nowych zdjęć do WebP i kopią pełnych wersji na innym dysku,
- zdjęcia robione telefonem i wysyłane prosto na kartę buta,
- galeria zdjęć produktu z powiększaniem po kliknięciu i usuwaniem pojedynczych zdjęć do kosza,
- naklejki z kodem QR (etykiety 100×150 mm) na pudełka i kartony, drukowane z zakresu
  numerów także przed dodaniem butów; skan telefonem otwiera kartę buta, paletę
  albo formularz nowego buta,
- dashboard sprzedaży, kosztów i stanu magazynu,
- prosty inspektor bazy danych.

<img width="991" height="841" alt="image" src="https://github.com/user-attachments/assets/7c786341-a9c5-4afe-8c4d-639ee8064130" />
<img width="973" height="782" alt="image" src="https://github.com/user-attachments/assets/7e9aba34-b906-43c7-8ad0-6454f09cd6f7" />
<img width="843" height="845" alt="image" src="https://github.com/user-attachments/assets/2a475baf-a3ec-400d-b281-a9871641a44f" />


## Technologie

- Python,
- Flask,
- SQLAlchemy,
- SQLite,
- Jinja2,
- HTML/CSS/JavaScript.

## Lokalny audyt miejsca zajmowanego przez zdjęcia

[Instrukcja bezpiecznego audytu i próbek kompresji](PHOTO_STORAGE.md) opisuje
niezależne narzędzie tylko do odczytu. Próby JPEG/WebP powstają wyłącznie na
prywatnych, ignorowanych kopiach; oryginały i baza pozostają bez zmian.
Ten sam dokument opisuje ręczne partie kompresji całego folderu (offline) oraz
[automatyczną kompresję przy synchronizacji](#automatyczna-kompresja-nowych-zdjęć).

## Analityka — część 1

Panel wyników ma wspólny zakres dla przychodu, liczby sprzedanych par, średniej,
mediany, zakresu cen i wykresu: Dziś / Ostatnie 7 dni / Ten miesiąc / Całość.
Domyślnie wybierany jest miesiąc. Zmiana okresu nie filtruje produktów wyszukiwarki
ani listy palet; wyszukiwanie i wybór okresu zachowują wzajemnie swoje ustawienia.

- Dziś to podgląd bez porównania dzień do dnia — sprzedaże bywają wpisywane zbiorczo.
- Ostatnie 7 dni obejmuje dzisiaj i 6 poprzednich dni; porównujemy z poprzednimi
  7 rozłącznymi dniami.
- Ten miesiąc obejmuje pierwszy dzień miesiąca do dziś; poprzedni zakres kończy
  się na analogicznym dniu poprzedniego miesiąca, nie później niż jego ostatni dzień.
- Całość obejmuje wszystkie rekordy oznaczone jako sprzedane, także bez daty
  lub z datą przyszłą; takie rekordy są wyraźnie sygnalizowane. Zakresy bieżące
  pomijają brakujące i przyszłe daty. Całość nie ma poprzedniego okresu.
- Dane bazują na wpisanej dacie sprzedaży, nie dniu kliknięcia. Przy uzupełnianiu
  zaległych sprzedaży trzeba wybrać rzeczywistą datę; aplikacja jej nie zgaduje.
- Brakująca lub niepoprawna cena nie jest ceną 0 zł. Taka para pozostaje w liczbie
  sprzedaży, ale nie w przychodzie, statystykach cen ani rankingu. Cena 0 zł jest poprawna.
- Przy braku wcześniejszego przychodu pokazujemy różnicę kwoty i par, bez
  procentu liczonego od zera. Brak średniej lub mediany jest oznaczony kreską.
- Osobna sekcja „Magazyn i zwrot zakupu” pokazuje stan obecny i całą historię,
  niezależnie od zakresu. To nie jest zysk netto ani marża.

Zmiana jest odczytowa, bez migracji danych. Obliczenia pieniężne używają Decimal
z zaokrągleniem do groszy. To podsumowanie aktualnych rekordów, nie niezmienna
historia transakcji: korekta daty, ceny lub cofnięcie statusu zmienia wyniki.
### Analityka — część 2

- Ranking „Top 10 najdroższych sprzedaży” obejmuje całą zapisaną historię,
  niezależnie od okresu wybranego we wskaźnikach. Sprzedaże bez daty mogą wejść
  do rankingu, jeśli mają poprawną cenę; nie wchodzą na oś czasu wykresu.
- Usunięto sekcje najstarszych niesprzedanych butów i palet wymagających uwagi.
- Wykres słupkowy pokazuje przychód według zapisanej daty sprzedaży. W zakresach
  dziennych, tygodniowych i miesięcznych pokazuje dni, również dni bez sprzedaży.
  W Całości pokazuje miesiące; historie dłuższe niż 36 miesięcy są agregowane
  do najwyżej 36 grup, bez odcinania wcześniejszych danych.
- Wskazanie słupka, dotknięcie lub fokus klawiatury pokazuje datę/zakres, przychód
  i liczbę par. Na telefonie wykres przewija się we własnym obszarze i zaczyna
  od najnowszych dat. Dostępna jest też natywna tabela danych bez JavaScriptu.
- Sprzedaże bez daty są opisane poza osią czasu z ich liczbą i znaną wartością;
  nie są sztucznie dopisywane do dzisiaj. Brak ceny nie jest ceną zero.
- Wykres nie jest porównaniem dzień do dnia. Przy zbiorczym uzupełnianiu wpisów
  nadal należy wskazać rzeczywistą datę sprzedaży.
- Podsumowanie magazynu ma zwarty układ 2×2 na telefonie. Nie dodano biblioteki
  wykresów ani zasobów z CDN; dane i podstawowy wykres są renderowane po stronie serwera.

Własny znak i subtelne ilustracje pozostają kolejną częścią wdrożenia.

## Interfejs — Material 3

Pierwsza partia wizualna wprowadza ciemny motyw inspirowany
Material Design 3: tonalne powierzchnie, wspólne kolory semantyczne, większe pola
dotykowe, widoczny fokus oraz lokalne ikony SVG. Nie wymaga zewnętrznych fontów,
CDN ani frameworka JavaScript. To własny lekki interfejs, nie oficjalna biblioteka Google.

Na stronie głównej formularz nowej palety jest zwijany; po błędzie otwiera się
automatycznie. Lista palet ma formę tabeli na komputerze i kart na telefonie.
Dashboard zachowuje dotychczasowe statystyki.

Druga partia wizualna porządkuje paletę i kartę buta:

- edycja notatek, kosztu oraz dodawanie produktu są zwijane; błędny formularz
  otwiera się automatycznie, bez utraty danych;
- formularz dodawania buta jest domyślnie rozwinięty przy każdym wejściu do palety
  i po dodaniu kolejnej pary; ręczne zwinięcie działa tylko do przeładowania strony;
- lista produktów pokazuje miniaturę, ID, nazwę i status; na telefonie przechodzi
  w kompaktowe wiersze kart, bez technicznego ID rekordu;
- karta buta ma galerię i osobny panel sprzedaży; na telefonie sprzedaż jest
  dostępna przed galerią, a usuwanie pozostaje w sekcji „Więcej działań”;
- przywrócenie dostępności wymaga potwierdzenia utraty danych sprzedaży;
- wspólny lokalny skrypt obsługuje zwijanie formularzy, nawigację po wierszach
  i podgląd zdjęć z przywracaniem fokusu po zamknięciu;
- formularze nadal działają jako natywne formularze HTML. Logika i schemat bazy
  nie zmieniają się w partiach wizualnych.

Nagłówek karty produktu zawiera pełny tekst `ID - nazwa`. Przycisk „Kopiuj do Excela”
kopiuje go jako jedną linię zwykłego tekstu. Ctrl+C przy zaznaczonym tytule także
pomija HTML, kolory i tło strony. Dostęp przez HTTP w LAN korzysta z wariantu
kopiowania niewymagającego nowoczesnego API schowka. Kopiowanie nie zmienia już
istniejącego formatowania komórki docelowej — wcześniej przyciemnioną komórkę
w arkuszu należy jednorazowo wyczyścić z formatowania.
Statusy są rozróżnione również kolorystycznie: dostępne pary są zielone,
sprzedane fioletowe, z odmiennymi obramowaniami i zachowanymi etykietami tekstowymi.

Trzecia partia zamyka podstawowy redesign:

- podgląd zdjęć działa jako natywny dialog: licznik, poprzednie/następne zdjęcie,
  strzałki klawiatury, poziome przesunięcie palcem, Escape i powrót fokusu;
- błąd wczytania obrazu pokazuje komunikat i możliwość ponowienia; dla jednego
  zdjęcia przyciski przełączania są wyłączone;
- usuwanie i cofanie sprzedaży mają dialog z domyślnym focusem na „Anuluj”;
  anulowanie niczego nie wysyła, a akceptacja wysyła formularz tylko raz;
- bez JavaScriptu przyciski operacji wymagających potwierdzenia są ukryte,
  pozostałe formularze działają, a zdjęcia otwierają się przez zwykłe linki;
- inspektor pokazuje podsumowania, odnośniki do rekordów, przewijane klawiaturą
  tabele i filtry lokalne palet oraz butów; powiązania zdjęć (dziesiątki tysięcy)
  są dzielone na strony po 200 i wyszukiwane po fragmencie ścieżki lub ID buta;
  filtry nie zmieniają rekordów ani statystyk;
- kwoty i procenty mają polski zapis („1 250,50 zł”, „12,5%”); pola formularzy
  przyjmują kwoty z przecinkiem albo kropką, jak dotąd;
- strony błędów zawierają instrukcję powrotu i nie zachęcają do ponawiania zapisu
  bez sprawdzenia aktualnego stanu.

Dialog potwierdzenia nie zastępuje autoryzacji ani CSRF. Logowanie i CSRF są już
wdrożone, podobnie jak automatyczne kopie bazy. Interfejs zakłada współczesną przeglądarkę
obsługującą natywne dialogi HTML (aktualny Chrome, Edge, Firefox lub Safari).

Po testach na rzeczywistych ekranach dopracowano czytelność: tło jest ciemniejsze,
powierzchnie mają chłodniejsze odcienie grafitu, jaśniejsze obramowania i oddzielone
poziomy kart. Turkusowo-zielony pozostaje akcentem działań i wyników.
Układ na dużych monitorach ma do 1760 px, a strona główna od 1280 px pokazuje
przyklejone podsumowanie magazynu i miesiąca obok listy palet. Na mniejszych ekranach
te dane pozostają w pełnych statystykach, bez dodatkowego powtarzania panelu.

Poprawiono również dopasowanie dużych zdjęć: powiększenie zawsze otwiera oryginalny
plik i oblicza rozmiar z dostępnej przestrzeni oraz naturalnych wymiarów obrazu.
Cały kadr pozostaje widoczny, proporcje są zachowane, a małe pliki nie są rozciągane
ponad oryginalny rozmiar. Dopasowanie aktualizuje się po zmianie rozmiaru okna.
Testy obejmują duże obrazy pionowe i poziome oraz mały obraz, nie tylko miniatury.

### Wyszukiwanie produktów

W magazynie i w palecie wyszukiwanie wymaga wszystkich wpisanych słów, w dowolnej
kolejności, z dowolnymi słowami pomiędzy nimi. Przykładowo „pier one 43” oraz
„43 sztyblety Pier One” znajdują „Pier One buty sztyblety czarne 43”. Nadal są to
dopasowania fragmentów tekstu, nie osobny filtr dokładnego rozmiaru.
Globalnie słowa mogą pasować do ID, nazwy lub kodu palety; w palecie tylko do ID
lub nazwy, z zachowaniem wybranego statusu. Białe znaki rozdzielają słowa,
powtórzenia nie zmieniają wyniku, a samo białe miejsce działa jak puste pole.
Procent i podkreślenie są znakami dosłownymi, nie symbolami wieloznacznymi.
Obsługa wielkości liter pozostaje zależna od dotychczasowego mechanizmu bazy;
nie dodano normalizacji polskich liter ani odmian wyrazów.

### Opcjonalne testy przeglądarkowe

Podstawowy zestaw testów pozostaje dostępny bez dodatkowych zależności:

```powershell
python -m unittest discover -s tests -v
```

Dodatkowo dostępny jest osobny zestaw Playwright, uruchamiający prawdziwą
przeglądarkę Edge w trybie bez okna. Korzysta z tymczasowej bazy i danych
demonstracyjnych oraz serwera wyłącznie na lokalnym, losowym porcie:

```powershell
python -m pip install -r requirements-ui.txt
python tests/browser_smoke.py -v
```

Wymagany jest zainstalowany Microsoft Edge. Testy sprawdzają szerokości 320, 390,
768 i 1440 px, brak poziomego przepełnienia stron, otwieranie formularza, fokus,
zachowanie danych po błędzie, obsługę klawiatury i brak zewnętrznych zasobów.
Zrzuty ekranu z danych demonstracyjnych trafiają do ignorowanego `.ui-artifacts/`.
Test kontrastu w podstawowym zestawie sprawdza wybrane pary tokenów tekst/tło;
nie zastępuje pełnego audytu dostępności.

## Struktura projektu

```text
app/
  __init__.py          # fabryka aplikacji create_app()
  main.py              # trasy HTTP magazynu
  auth.py              # konto właściciela, sesje, limity logowania, CSRF
  owner.py             # polecenia konta właściciela (działają przy włączonej aplikacji)
  formatting.py        # polski zapis kwot i liczb
  analytics.py         # obliczenia sprzedaży i wykresu
  backup.py            # automatyczne kopie bazy i ich rotacja
  media.py             # bezpieczny dostęp do zdjęć i podglądy WebP
  photo_compress.py    # kompresja nowych zdjęć przy synchronizacji
  photo_upload.py      # zdjęcia wysyłane z telefonu na kartę buta
  labels.py            # naklejki z kodem QR do druku
  validation.py        # walidacja formularzy
  database.py          # konfiguracja SQLite / SQLAlchemy
  models.py            # modele: Pallet, Shoe, ShoePhoto
  static/              # CSS, JavaScript i ikona
  templates/           # szablony Jinja2
tools/                 # narzędzia offline do audytu, archiwum i migracji zdjęć
tests/                 # testy unittest i opcjonalne testy przeglądarkowe
requirements.txt       # zależności Pythona
```

Lokalnie aplikacja korzysta też z plików, które nie powinny trafiać do repozytorium:

```text
inventory.db           # lokalna baza SQLite
PALETY/                # prywatne zdjęcia produktów
.thumb_cache/          # lokalny cache podglądów zdjęć
backups/               # automatyczne kopie bazy (domyślna lokalizacja)
KOSZ_ZDJEC/            # zdjęcia usunięte w aplikacji (do przywrócenia)
magazynier.ini         # lokalne ustawienia: folder kopii bazy, pełnych wersji zdjęć, adres naklejek
```

Te ścieżki są ignorowane przez `.gitignore`.

## Uruchomienie lokalne

1. Utwórz i aktywuj środowisko wirtualne:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```

2. Zainstaluj zależności:

```powershell
pip install -r requirements.txt
```

3. Przy pierwszym uruchomieniu utwórz konto właściciela lokalnie w terminalu:

```powershell
python -m app.owner init-owner
```

Podaj hasło dwukrotnie (minimum 12 znaków). Znaki nie będą wyświetlane podczas
wpisywania. Nie przekazuj hasła jako argumentu polecenia ani nie zapisuj go w repozytorium.
Polecenie nie nadpisuje istniejącego konta i nie usuwa danych magazynu.

4. Uruchom aplikację:

```powershell
python -m app.main
```

Aplikację obsługuje serwer Waitress (z `requirements.txt`), który bez problemu
obsłuży jednocześnie komputer i telefon. Bez zainstalowanego Waitress uruchomi się
awaryjnie serwer testowy Flaska — terminal o tym poinformuje.

5. Otwórz w przeglądarce i zaloguj się ustawionym hasłem:

```text
http://localhost:5000
```

### Logowanie i ochrona — partia 3

- Nie ma domyślnego hasła ani rejestracji w przeglądarce. Bez utworzonego konta
  magazyn pozostaje zamknięty, a ekran logowania wyświetla instrukcję konfiguracji.
- Konto ma jedno hasło właściciela, zapisane jako skrót scrypt z losową solą.
- Zwykła sesja trwa maksymalnie 12 godzin. „Zapamiętaj to urządzenie” tworzy trwałe
  ciasteczko na maksymalnie 30 dni. W obu przypadkach termin sprawdza też serwer.
  Przywracanie sesji przez samą przeglądarkę zależy od jej ustawień.
- Wylogowanie unieważnia aktualną sesję po stronie serwera. Zmiana hasła usuwa
  wszystkie sesje i zapamiętane urządzenia.
- Limit logowania: 5 prób z jednego adresu w oknie 5 minut i 30 prób łącznie
  w tym samym oknie. Limity są trwałe, wspólne dla procesów i nie resetują się
  przez ponowne uruchomienie. Aplikacja nie ufa nagłówkowi X-Forwarded-For.
- Flask-WTF chroni logowanie, wylogowanie i wszystkie formularze zapisu przez CSRF.
  Token jest związany z sesją logowania i nie wygasa po godzinie bezczynności,
  więc formularz otwarty od rana nadal zapisze dane. Po wylogowaniu stary
  formularz trzeba odświeżyć.
- Ochrona obejmuje strony, zdjęcia i inspektor. Publiczne są jedynie logowanie,
  pliki interfejsu i `/health` ze statusem procesu. Strony mają no-store.
  Zdjęcia mogą zostać zapisane wyłącznie w prywatnej pamięci podręcznej tej
  przeglądarki (`private`) i pozostają w niej po wylogowaniu — na cudzym
  urządzeniu wyczyść dane przeglądania.
- Dane dostępu są oddzielone od magazynu: `.auth.sqlite3` przechowuje skrót hasła,
  skróty losowych tokenów sesji i liczniki prób. `.session-key` podpisuje ciasteczka.
  Oba pliki są prywatne i ignorowane przez Git, również pliki dziennika SQLite.
- Normalne uruchomienie nie włącza debuggera i korzysta z serwera Waitress;
  automatyczne kopie bazy opisano w sekcji „Kopie zapasowe bazy”.

### Kopie zapasowe bazy

- Aplikacja sama kopiuje `inventory.db`: przy każdym starcie, po zapisie zmian
  (najwyżej raz na godzinę) i zawsze tuż przed usunięciem palety. Jeśli kopia
  przed usunięciem się nie uda, paleta nie zostanie usunięta.
- Kopia powstaje przez mechanizm kopii SQLite, więc jest spójna także podczas pracy
  aplikacji, i przechodzi kontrolę integralności. Niezmieniona baza nie jest
  kopiowana ponownie.
- Domyślny folder to `backups/` obok bazy (ignorowany przez Git). Kopia na tym samym
  dysku chroni przed pomyłką i uszkodzeniem pliku, nie przed awarią dysku — lepiej
  wskazać drugi dysk lub folder synchronizowany z chmurą w lokalnym pliku
  `magazynier.ini` obok `inventory.db` (ignorowany przez Git, działa niezależnie
  od sposobu uruchomienia):

```ini
[backup]
folder = D:\Magazynier-kopie
```

- Zmienna środowiskowa `MAGAZYNIER_BACKUP_DIR` ma pierwszeństwo przed plikiem,
  np. dla jednorazowego uruchomienia. Ścieżka względna oznacza folder wewnątrz
  katalogu danych. Uszkodzony plik ustawień zatrzymuje start z komunikatem,
  zamiast po cichu zapisywać kopie gdzie indziej.

- Zachowywane są: 10 najnowszych kopii, najnowsza z każdego z ostatnich 14 dni,
  najnowsza z każdego z 12 miesięcy oraz kopie sprzed usunięcia palety z 90 dni.
  Starsze kopie są usuwane; inne pliki w folderze nie są nigdy ruszane.
- Kopiowana jest tylko baza magazynu. Zdjęcia, `.auth.sqlite3` i `.session-key`
  nie trafiają do kopii (hasło odtworzysz poleceniem resetu).
- Przy każdej kopii w tym samym folderze odświeżana jest też jedna kopia bazy
  konta właściciela: `auth-latest.sqlite3` (skrót hasła i sesje). Rotacja jej
  nie usuwa. Utracone hasło łatwiej jednak ustawić od nowa poleceniem
  `reset-owner-password` niż odtwarzać z kopii.
- Pierwsza kopia nowej instalacji powstaje po pierwszym zapisie danych. Przy
  starcie kopia powstaje, zanim aplikacja zaktualizuje strukturę bazy, więc zawsze
  istnieje kopia sprzed aktualizacji.
- Stan kopii (ostatnia kopia, folder, rozmiar, ewentualny błąd) widać w Inspektorze.
- Przywracanie: zatrzymaj aplikację, zmień nazwę obecnego `inventory.db`
  (np. na `inventory-przed-przywroceniem.db`), skopiuj wybraną kopię jako
  `inventory.db` i uruchom aplikację ponownie.

Reset zapomnianego hasła (wyłącznie lokalnie na komputerze z magazynem):

```powershell
python -m app.owner reset-owner-password
```

Polecenia `python -m app.owner` dotykają tylko pliku konta `.auth.sqlite3`, więc
działają także wtedy, gdy aplikacja jest włączona — reset od razu wylogowuje
wszystkie urządzenia. Starsze polecenia `python -m flask --app app:create_app
init-owner` i `reset-owner-password` nadal działają, ale tylko przy wyłączonej
aplikacji.

Reset zachowuje produkty, sprzedaż i zdjęcia, ale wylogowuje wszystkie urządzenia
i zeruje limit prób. Nie usuwaj bazy konta jako sposobu resetowania hasła.
Na telefonie w tej samej zaufanej sieci użyj adresu komputera i portu 5000,
a następnie tego samego hasła. Samo logowanie nie szyfruje HTTP — nie otwieraj
portu routera i nie używaj aplikacji w niezaufanej sieci bez szyfrowanego połączenia.

### Konfiguracja i testy — partia 1

Domyślna baza i zdjęcia są odnajdywane względem katalogu projektu, nie bieżącego
katalogu terminala. Istniejące dane nie są przenoszone. Dotychczasowe uruchomienie
`python -m app.main` oraz `python app/main.py` pozostają dostępne.

Aplikację można również utworzyć przez fabrykę `app.create_app()`; alternatywny start
(serwer testowy Flaska, bez Waitress — do diagnostyki):

```powershell
python -m flask --app app:create_app run --host 0.0.0.0
```

Samo importowanie modułów nie otwiera bazy, nie tworzy katalogów i nie aktualizuje
schematu. Inicjalizacja następuje dopiero podczas wywołania fabryki. Przy osadzaniu
aplikacji można przekazać `DATA_ROOT` — katalog zawierający `inventory.db` i `PALETY`.
Ścieżka względna jest rozwiązywana względem projektu. Nie wskazuj przypadkowego
katalogu: nowa lokalizacja oznacza nowy magazyn, a nie przeniesienie starego.

Testy korzystają wyłącznie z tymczasowych baz i zdjęć; tryb `TESTING` wymaga
oddzielnego `DATA_ROOT`. Nie wymagają instalowania dodatkowych zależności:

```powershell
python -m unittest discover -s tests -v
```

Partia 1 przygotowała fundament. Logowanie i CSRF opisano w partii 3 powyżej;
automatyczne kopie bazy są już wdrożone, a produkcyjny serwer pozostaje do osobnego wdrożenia.

### Walidacja i media — partia 2

- Formularze sprawdzają wymagane pola, duplikaty, długości tekstów i poprawność dat.
- Ceny przyjmują przecinek lub kropkę, maksymalnie dwa miejsca po przecinku,
  zakres od 0 do 9 999 999 999,99 zł. Ujemne kwoty, NaN, nieskończoność i zapis
  wykładniczy są odrzucane. Schemat przechowywania cen nie zmienia się w tej partii.
- Po błędzie strona zwraca HTTP 422, pokazuje podsumowanie i zachowuje dane formularza.
  Przy włączonym JavaScript błędy pojawiają się też przy odpowiednich polach.
  Poprawny zapis kończy się przekierowaniem z jednorazowym potwierdzeniem.
- Kody palet i ID muszą być bezpiecznymi nazwami katalogów Windows; istniejące
  rekordy nie są automatycznie przemianowywane.
- Adresy mediów udostępniają tylko istniejące obrazy z `PALETY/`. Starszy układ
  `<KOD_PALETY>/<ID_BUTA>/zdjecie.jpg` działa tylko dla poprawnie przypisanych
  rekordów zdjęć w bazie. Brak możliwości pobrania bazy, konfiguracji czy kodu
  przez trasę mediów. Nowe zdjęcia umieszczaj w standardowym katalogu `PALETY/`.
- Synchronizacja informuje o liczbie dodanych i usuniętych powiązań oraz brakujących
  folderach. Błąd w trakcie synchronizacji wycofuje transakcję i nie usuwa żadnego
  pełnego zdjęcia (patrz kompresja poniżej).

Do podpisywania sesji z potwierdzeniami aplikacja tworzy lokalny plik `.session-key`
w katalogu danych. Jest ignorowany przez Git; nie publikuj go ani nie edytuj ręcznie.
Klucz pozostaje taki sam po restarcie. Samych danych błędnego formularza nie zapisuje
się w ciasteczkach. Obecnie klucz służy również do sesji logowania i tokenów CSRF.

## Zdjęcia produktów

Najprościej dodać zdjęcia z telefonu: na karcie buta przycisk *Dodaj zdjęcia* otwiera
aparat albo galerię, a wybrane zdjęcia (do 30 naraz, każde do 40 MB) wysyłają się od razu.
Aplikacja sprawdza, czy to JPG, PNG albo WebP, i zapisuje je w folderze buta pod nazwą
z datą i godziną (np. `20261219_153012.jpg`, kolejne z dopiskiem `_2`), nigdy nie
nadpisując istniejących plików. Jeśli choć jeden plik jest zły, nie zostaje żaden.
Potem działa zwykła synchronizacja tego buta: zdjęcia są podpinane, a przy
skonfigurowanym folderze pełnych wersji od razu zmniejszane do WebP.
Format HEIC (iPhone) nie jest obsługiwany — przeglądarka telefonu zwykle sama
zamienia go na JPG, a jeśli nie, ustaw w aparacie zapis w formacie JPG.

Zdjęcia można też umieszczać ręcznie w lokalnym katalogu `PALETY` według schematu:

```text
PALETY/<KOD_PALETY>/<ID_BUTA>/plik.jpg
```

Przykład:

```text
PALETY/PALETA_A/A001/zdjecie1.jpg
```

Następnie w aplikacji można użyć przycisku synchronizacji zdjęć dla jednego buta albo całej palety.

### Automatyczna kompresja nowych zdjęć

Zdjęcia z telefonu zajmują po 3–5 MB. Gdy w `magazynier.ini` wskazany jest folder
pełnych wersji (najlepiej na innym dysku), synchronizacja sama zmniejsza nowe zdjęcia:

```ini
[photos]
originals = I:\MAGAZYNIER_ORYGINALY
```

Dla każdego pliku JPG/PNG w folderze buta, po kolei:

1. powstaje WebP o jakości 82 i najwyżej 1600 px na dłuższym boku, z poprawnym
   obrotem i bez danych GPS/EXIF — tak samo jak w ręcznych partiach kompresji;
2. pełny plik jest kopiowany do folderu pełnych wersji z tą samą ścieżką
   (np. `I:\MAGAZYNIER_ORYGINALY\PALETY\PALETA_A\A001\zdjecie1.jpg`), a kopia jest
   sprawdzana sumą SHA-256; istniejący inny plik nigdy nie jest nadpisywany
   (dostaje nazwę `zdjecie1-2.jpg`);
3. WebP trafia obok jako `zdjecie1.m82-<skrót>.webp`, a powiązania w bazie
   przechodzą na niego w tej samej transakcji co synchronizacja (numer i kolejność
   zdjęcia zostają);
4. dopiero po zapisaniu bazy pełny plik znika z folderu buta.

Każde zdjęcie dopisuje wiersz do `kompresja.jsonl` w folderze pełnych wersji
(ścieżka, suma SHA-256, rozmiary). Przerwanie w dowolnym momencie zostawia pełny
plik w folderze; JPG, obok którego jest już jego WebP, nie jest ponownie podpinany,
a następna synchronizacja kończy pracę. Uszkodzone pliki i takie, z których WebP
wyszedłby większy, zostają bez zmian.

Jedno kliknięcie kompresuje zdjęcia przez najwyżej 45 sekund (ok. 50 zdjęć). Resztę
aplikacja podpina na razie w pełnej wersji i podaje, ile zostało — wystarczy
kliknąć synchronizację jeszcze raz. Gdy folder pełnych wersji jest niedostępny
(np. odłączony dysk), zdjęcia są podpinane bez kompresji, a aplikacja o tym informuje.
Folder musi być pełną ścieżką poza katalogiem danych; zmienna środowiskowa
`MAGAZYNIER_ORIGINALS_DIR` ma pierwszeństwo przed plikiem. Bez tego ustawienia
synchronizacja działa jak wcześniej i niczego nie kompresuje.

Folder pełnych wersji to jedyna kopia zdjęć w pełnej jakości — nie usuwaj go
i obejmij go własną kopią zapasową, jeśli to możliwe.

Złe zdjęcie usuniesz przyciskiem kosza pod zdjęciem w galerii produktu (z potwierdzeniem).
Plik nie znika: trafia do folderu `KOSZ_ZDJEC/` z tą samą ścieżką co wcześniej, np.
`KOSZ_ZDJEC/PALETY/PALETA_A/A001/zdjecie1.jpg`, bo zostawiony w folderze buta
wróciłby przy następnej synchronizacji. Aby przywrócić zdjęcie, przenieś plik z powrotem
do folderu buta i zsynchronizuj zdjęcia. Kosz nigdy nie nadpisuje wcześniej usuniętego
pliku o tej samej nazwie i nie jest dostępny przez aplikację; opróżniasz go ręcznie.
Zdjęcie przypisane ręcznie spoza folderu buta jest tylko odpinane, a plik zostaje na miejscu.

Listy produktów i galeria pokazują lekkie podglądy WebP (240 px po krótszym boku
dla miniatur, 960 px po dłuższym w galerii), tworzone przy pierwszym wyświetleniu
w ignorowanym katalogu `.thumb_cache/`. Podglądy nie zmieniają plików w `PALETY`,
a powiększenie zawsze pokazuje plik z folderu buta. Podgląd odświeża się sam po podmianie zdjęcia;
katalog `.thumb_cache/` można w każdej chwili usunąć — odtworzy się w miarę przeglądania.

Oznaczenie sprzedaży i przywrócenie dostępności podają wprost docelowy status.
Podwójne kliknięcie albo wysłanie formularza z nieaktualnej karty niczego nie
cofa i nie kasuje zapisanej ceny ani daty — aplikacja informuje, że nic nie zmieniono.

## Naklejki z kodem QR

Naklejki są przygotowane pod etykiety 100×150 mm (np. drukarka termiczna Xprinter):

- **Pudełko z butami** — numer buta (np. `BL030`), pod nim kod QR i kod palety.
  Naklejki mają ok. 33×30 mm: 15 sztuk (3 kolumny × 5 rzędów) na jednym arkuszu,
  z kropkowanymi liniami do cięcia; 16. naklejka zaczyna kolejny arkusz.
  Na stronie palety: *Naklejki* → *Od numeru* i *Ile naklejek* → *Drukuj naklejki
  na pudełka*. Numery nie muszą jeszcze istnieć w magazynie: aplikacja zapamiętuje
  ostatni wydrukowany numer palety i następnym razem podpowiada pierwszy numer bez
  buta i bez naklejki. Ponowny wydruk starszych numerów ani numerów z innym
  przedrostkiem tego nie zmienia. Pojedynczą naklejkę istniejącego buta drukuje
  przycisk *Drukuj naklejkę* na karcie produktu.
- **Karton z butami w folii** — jedna naklejka na cały karton: kod QR i kod palety
  (np. `BOX_BL`), obrócone wzdłuż dłuższego boku etykiety.

Przycisk otwiera stronę wydruku i od razu okno drukowania przeglądarki: wybierz
drukarkę, rozmiar papieru 100×150 mm, marginesy *brak* i skalę 100%. Każdy arkusz
(i każda naklejka na karton) to osobna strona, bez pustej etykiety na końcu. Dopisek `?podglad=1` w adresie
strony wydruku pokazuje podgląd bez otwierania okna drukowania.

Kod QR prowadzi do `/k/<kod>` w aplikacji:

- numer istniejącego buta otwiera jego kartę, a kod palety — stronę palety;
- numer, którego jeszcze nie ma, otwiera paletę o pasującym przedrostku (`BL` →
  `BOX_BL`) z formularzem nowego buta i wpisanym numerem — wystarczy dodać nazwę;
- nieznany kod wraca na stronę główną z komunikatem.

Adres w kodzie QR musi być osiągalny z telefonu. Gdy drukujesz z komputera przez
`localhost`, aplikacja wstawia adres tego komputera w sieci lokalnej (np.
`http://192.168.1.20:5000`); strona wydruku zawsze pokazuje, jaki adres trafi do kodów.
Jeśli adres komputera się zmieni, stare naklejki przestaną się otwierać, dlatego
warto przypisać komputerowi stały adres w routerze albo wpisać go na stałe:

```ini
[labels]
address = http://192.168.1.20:5000
```

Zmienna środowiskowa `MAGAZYNIER_LABEL_ADDRESS` ma pierwszeństwo przed plikiem.
Kod jest wydrukowany także tekstem, więc zawsze można go wpisać w wyszukiwarkę.

## Dane lokalne i bezpieczeństwo przed publikacją

Repozytorium zostało przygotowane tak, aby nie wysyłać na GitHub prywatnych danych operacyjnych:

- baza `inventory.db` jest ignorowana,
- katalog `PALETY/` ze zdjęciami jest ignorowany,
- katalog `.thumb_cache/` jest ignorowany,
- kosz zdjęć `KOSZ_ZDJEC/`, kopie `backups/` i lokalny `magazynier.ini` są ignorowane,
- pliki `.env` są ignorowane,
- `.auth.sqlite3` z danymi dostępu i `.session-key` z kluczem sesji są ignorowane,
- lokalne środowiska wirtualne są ignorowane,
- pliki IDE i cache Pythona są ignorowane.

W obecnym kodzie nie ma kluczy API, tokenów ani haseł. Konfiguracja bazy wskazuje na lokalny plik SQLite i nie zawiera sekretów.

## Uwaga produkcyjna

Aplikacja jest lokalnym narzędziem magazynowym z logowaniem i CSRF, nie gotowym
publicznym serwisem. HTTP w LAN nie szyfruje hasła ani ciasteczek. Nie wystawiaj
portu 5000 do Internetu, nie uruchamiaj debuggera i ogranicz Zaporę Windows do
zaufanej sieci. Aplikacja działa na serwerze Waitress; dostęp zdalny i HTTPS
wymagają osobnej konfiguracji. Przy HTTPS należy włączyć SESSION_COOKIE_SECURE. Automatyczne kopie
bazy działają od razu; warto tylko wskazać im drugi dysk w `magazynier.ini`.
