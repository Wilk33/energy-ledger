# Battery Charge Controller

Aplikacja steruje ładowaniem baterii Deye z sieci w dwóch niezależnych segmentach:

- nocnym przez `Prog1 Capacity` i `Prog1 Charge`,
- dziennym przez `Prog4 Capacity` i `Prog4 Charge`.

Nie ma Ingressu. Cała konfiguracja znajduje się w ustawieniach aplikacji, a bieżące nastawy są dostępne przez MQTT Discovery.

## Taryfa w zakładce Konfiguracja

Po aktualizacji z 1.2.2 pozostaw **manual**, aby zachować własne godziny, synchronizację Prog5 i dotychczasowe działanie. Przełączniki ładowania, progi i cele SOC oraz kalibracja czasu pozostają zapisane. Aby użyć gotowego profilu, wybierz taryfę, sprawdź ustawienia dni wolnych i zegara, zapisz i zrestartuj dodatek. Dziennik pokaże wynikowe godziny lokalne. Pola innych profili mogą pozostać widoczne w formularzu.

| Profil | Noc - Prog1 | Dzień - Prog4 | Prog5 Time |
| --- | --- | --- | --- |
| G11 | Własne godziny nocne | Własne godziny z pól G11 i manual przez cały rok | Pomijany |
| G12 | 22:00 - 05:55 | 13:00 - 14:55 | Pomijany |
| G12w | 22:00 - 05:55 | 13:00 - 14:55 | Pomijany |
| G13 od 1 kwietnia do 30 września | 22:00 - 06:55 | 13:00 - 18:55 | 19:00 |
| G13 od 1 października do 31 marca | 21:00 - 06:55 | 13:00 - 15:55 | 16:00 |
| manual | Własne godziny nocne | Własne godziny letnie i zimowe | Według ustawień, jeśli podano encję |

Podano okna sterownika. W G12, G12w i G13 sterownik zaczyna reset 5 minut przed końcem tańszej strefy w dni robocze. Początek okna dopuszcza ładowanie. Faktyczny start zależy od SOC, wyliczonego czasu oraz opcjonalnego warunku prognozy nocnej.

- **G11** ma jedną strefę. Ustaw `night_start`, `night_end`, `winter_day_start` i `winter_day_end`. Te same godziny obowiązują latem i zimą.
- **G12 i G12w** mają identyczne okna sterownika. G12w ma dodatkowo całą dobę poza szczytem w dni wolne. Tak samo jak w G13, włączenie ładowania w te dni dopuszcza tylko dwa zwykłe okna.
- **G13** wymaga encji `Prog5 Time`. Daty zmiany godzin taryfy są stałe. Wieczór wyznacza początek nocy, a data poranka wybiera sezon suwaków nocnych. Ustawienia początku lata i zimy nadal wybierają właściwe suwaki SOC dla każdego profilu.
- **manual** pozwala ustawić noc przez północ i dwa sezonowe okna dzienne. Domyślne godziny z wersji 1.2.2 to 22:00 - 06:55, latem 16:10 - 18:55 i zimą 13:10 - 15:55. Jeśli podasz encję Prog5 Time, jej godzina musi wypadać po końcu okna dziennego.

**Godziny w falowniku ustawia użytkownik.** Upewnij się, że Prog1 i Prog4 są aktywne w odpowiednich godzinach. Przykładowo G13 zimą pozwala zacząć już o 21:00, co wymaga zgodnego programu falownika. Sterownik może zmieniać tylko godzinę Prog5 w G13 i w trybie manual z podaną encją. W G11, G12 i G12w pomija tę encję także wtedy, gdy pozostała w ustawieniach po zmianie profilu.

## Dni wolne i zegar

Domyślnie oba okna są zablokowane w soboty, niedziele i polskie święta ustawowe. Kalendarz działa lokalnie i obejmuje święta ruchome oraz Wigilię od 2025 roku. Obowiązuje bieżąca data lokalna. W piątek o północy sterownik przerywa sesję i wykonuje reset. Po niedzieli może ładować od poniedziałku od 00:00, jeśli poniedziałek jest roboczy. Ta sama reguła obowiązuje przy restarcie i na granicy święta. Aby ładować codziennie w podanych oknach, włącz **Ładowanie w soboty, niedziele i święta**.

Domyślnie godziny odpowiadają strefie lokalnej, zwykle Europe/Warsaw. **Stały czas zimowy licznika** włącz wyłącznie wtedy, gdy licznik przez cały rok pracuje według UTC+01:00. W Polsce latem okno G12 będzie wtedy trwało od 23:00 do 06:55 czasu lokalnego. Godzina Prog5 jest przeliczana na lokalny zegar falownika. Blokada dni wolnych nadal działa od lokalnej północy. Zmiana czasu urzędowego i zmiana sezonu G13 to osobne zdarzenia.

Godziny profili pochodzą z [taryfy TAURON Dystrybucja na rok 2026, strony 1 i 2](https://www.tauron.pl/-/media/offer-documents/firma/taryfa-msp/oplaty-dystrybucyjne/wyciag-typu-g-z-taryfy-td-sa.ashx). Przy innych godzinach operatora wybierz manual.

## Encje MQTT

Aplikacja tworzy dokładnie:

- osiem suwaków: osobne progi i cele SOC dla lata i zimy, niezależnie dla nocy oraz dnia,
- dwa przełączniki: ładowanie nocne i ładowanie dzienne,
- sensor czasu do planowanego startu,
- sensor czasu do twardego końca okna.

Przy włączonym warunku prognozy powstaje dodatkowy suwak „Nocny próg prognozy produkcji”.

## Opcjonalny warunek prognozy produkcji

W konfiguracji włącz `forecast_condition_enabled` i podaj `forecast_entity`.
Pole encji jest opcjonalnym ustawieniem Supervisora; może wymagać włączenia
wyświetlania opcji opcjonalnych. Przełącznik aktywuje wykorzystanie tego pola,
nie steruje jego dynamicznym ukrywaniem w standardowym formularzu dodatku.
Po zapisaniu zrestartuj dodatek.

Encja musi podawać prognozowaną energię w kWh. Dobierz prognozę właściwego dnia:
przed północą „jutro”, po północy „dzisiaj” oznaczają dzień po ładowaniu nocnym.
Aplikacja odczytuje stan wskazanej encji bez samodzielnej zmiany jej daty lub jednostek.

Suwak ma zakres 1-100 kWh, krok 1 kWh i początkową wartość 20 kWh. Wartość jest
zapamiętywana po restarcie. Start wymaga spełnienia dotychczasowych zasad SOC,
czasu i włączenia segmentu oraz prognozy mniejszej od tego progu.
Przykład dla progu 20 kWh: prognoza 15 kWh dopuszcza start, 20 lub 30 kWh blokuje.

`unknown`, `unavailable`, brak encji, błąd odczytu, wartość ujemna i nieliczbowa
oznaczają powrót do standardowych zasad SOC. Zero kWh jest poprawną prognozą.
Warunek jest sprawdzany ponownie w cyklu i po zmianie encji prognozy. Blokada
nie oznacza zakończenia nocnego okna: późniejsza niższa prognoza może dopuścić start.
Nie jest wtedy pokazywany czas planowanego startu. Prognoza nie przerywa sesji,
która już wystartowała, i nie wpływa na ładowanie dzienne.

Po wyłączeniu funkcji i restarcie dodatkowy suwak jest usuwany z MQTT Discovery,
ale jego wartość pozostaje zapisana na wypadek ponownego włączenia funkcji.

Nie tworzy kopii bieżącego SOC, sezonu, decyzji ani stanów zapisów. Te informacje są dostępne w oryginalnych encjach Deye i dzienniku aplikacji.

Oba przełączniki są wyłączone przy pierwszym uruchomieniu. Ich późniejszy stan jest zachowywany po restarcie. Wyłączenie aktywnego segmentu natychmiast wyłącza Grid Charge i uruchamia pełny reset.

Domyślnie oba sezony nocne mają próg 30 procent i cel 80 procent. Oba sezony dzienne mają próg 75 procent i cel 80 procent. Aktualizacja z wersji 1.0.0 kopiuje dotychczasową wartość nocną do ustawień noc lato i noc zima, a wartość dzienną do ustawień dzień lato i dzień zima.

## Sposób działania

Gdy SOC spadnie poniżej progu, aplikacja oblicza czas potrzebny do celu i czeka do ostatniego bezpiecznego momentu rozpoczęcia. Model nocny używa 157 minut dla 80 punktów SOC i 15 minut zapasu. Model dzienny używa 201 minut dla 80 punktów SOC oraz korekty końcówki powyżej 98 procent.

Jeśli obliczony start wypada przed początkiem okna, sterownik rozpoczyna ładowanie przy pierwszej ocenie w oknie, o ile spełniono warunki startu. Cel SOC pozostaje taki, jak na suwaku. Koniec okna zawsze wymusza reset, także przy nieosiągniętym celu lub niedostępnym SOC.

Rozpoczęcie segmentu wykonuje kolejno:

1. Ustawienie celu Capacity właściwego programu.
2. Odczyt kontrolny Capacity.
3. Ustawienie `Allow Grid & Gen` właściwego programu.
4. Odczyt kontrolny trybu.
5. Włączenie Grid Charge.
6. Odczyt kontrolny Grid Charge.

Pełny reset wykonuje kolejno:

1. Wyłączenie i potwierdzenie Grid Charge.
2. Ustawienie Capacity Prog1-Prog6 na wartość resetu, domyślnie 20 procent.
3. Ustawienie Charge Prog1-Prog6 na `Allow Gen`.

Brak odczytu kontrolnego jest traktowany jako stan niepewny. Aplikacja nie przechodzi wtedy do kolejnego kroku uruchomienia i próbuje pozostawić Grid Charge wyłączony.

Przy aktywnej synchronizacji sterownik odczytuje `Prog5 Time` przy uruchomieniu. Jeżeli wartość jest już zgodna z bieżącym sezonem, aplikacja nie wykonuje zapisu. Kolejne sprawdzenie następuje dopiero po zmianie oczekiwanej godziny lokalnej. Chwilowy stan `unavailable` nie jest traktowany jako inna godzina.

Po rzeczywistym zapisie aplikacja czeka domyślnie do 30 sekund na oczekiwaną wartość i ponawia sam odczyt co 2 sekundy. Nie wysyła ponownie polecenia przy każdej opóźnionej odpowiedzi. Parametry `verify_timeout_seconds` i `verify_poll_seconds` można zmienić w konfiguracji.

## Kontrola ustawień po 5 minutach

Po zakończeniu sekwencji startowej aplikacja planuje dodatkową kontrolę za
5 minut. Odczytuje Capacity i Charge aktywnego programu (Prog1 nocą lub Prog4
w dzień) oraz Grid Charge. Przy niezgodności ponawia wyłącznie brakujące
ustawienie i sprawdza jego odczyt. Zgodne parametry nie są ponownie zapisywane.
Po naprawie sprawdzany jest cały zestaw trzech parametrów.

Kontrola jest powtarzana co 5 minut od zakończenia poprzedniej kontroli lub
naprawy, aż do końca sesji. Restart wznawiający aktywną sesję planuje kontrolę
za 5 minut. Zegar uwzględnia ten termin niezależnie od `evaluation_seconds`.
Koniec okna, osiągnięcie celu i blokada dni wolnych mają pierwszeństwo przed naprawą.
Chwilowy brak SOC odkłada kontrolę; przekroczenie limitu braku SOC resetuje sesję.

Jeżeli naprawa nie zostanie potwierdzona w czasie i liczbie prób określonych
w konfiguracji, sterownik próbuje awaryjnie wyłączyć Grid Charge i zapisuje
błąd. Sesja zostaje zatrzymana i nie startuje automatycznie ponownie w tym
samym oknie. Dziennik podaje również błąd, jeśli awaryjne wyłączenie nie
zostało potwierdzone.

Log INFO zawiera „Potwierdzenie HA” oraz „Kontrola po 5 min” z identyfikatorem
encji, wartością oczekiwaną i odczytaną. DEBUG zawiera każdy odczyt podczas
oczekiwania na zapis. Jest to potwierdzenie stanu encji HA, nie bezpośredni
odczyt rejestru falownika ani potwierdzenie przepływu prądu ładowania.
Ręczna zmiana parametru w Deye podczas aktywnej sesji zostanie potraktowana
jak niezgodność. Do zatrzymania automatyki służy przełącznik danego segmentu.

## Pierwsze uruchomienie

1. Sprawdź wszystkie identyfikatory encji Deye w ustawieniach.
2. Uruchom aplikację z oboma przełącznikami automatyki wyłączonymi.
3. Sprawdź dziennik oraz, jeśli dotyczy, wartość `Prog5 Time`.
4. Włącz jeden segment i obserwuj oryginalne encje Deye.
5. Zweryfikuj na instalacji kolejność zapisu oraz fizyczne zachowanie falownika.

Jeżeli skonfigurowana encja nie istnieje, aplikacja wypisuje w dzienniku pełną listę brakujących identyfikatorów. Wartość należy porównać z identyfikatorem encji widocznym w Home Assistant, a następnie poprawić ją w zakładce Konfiguracja aplikacji.

Testy automatyczne nie potwierdzają fizycznego zapisu przez konkretny firmware falownika.
