# Changelog

## 1.3.0

- W zakładce Konfiguracja można wybrać G11, G12, G12w, G13 TAURON lub własny harmonogram (manual). Domyślny tryb manual zachowuje godziny po aktualizacji.
- Dodano zgodę na ładowanie w soboty, niedziele i święta oraz opcję stałego czasu zimowego licznika. Domyślnie obie opcje są wyłączone.
- G11, G12 i G12w działają bez odczytu i zapisu Prog5 Time. G13 synchronizuje tę godzinę automatycznie.
- Sterownik uwzględnia otwarcie okna i planowany start przy ustalaniu następnej oceny. Koniec okna wywołuje reset również przy chwilowym braku SOC.
- Bez zmian pozostają encje MQTT, nastawy i cel SOC, kalibracja czasu, warunek prognozy i kontrola po 5 minutach.

## 1.2.2

- Dodano kontrolę Capacity aktywnego programu, trybu Charge i Grid Charge po 5 minutach od zakończenia startu.
- Podczas sesji kontrola jest powtarzana co 5 minut. Niezgodność powoduje ponowienie tylko brakującego ustawienia z dotychczasowym odczytem kontrolnym i ograniczoną liczbą prób.
- Zgodne ustawienia są tylko odczytywane. Nieudana naprawa powoduje próbę awaryjnego wyłączenia Grid Charge i zakończenie sesji z błędem, bez automatycznego restartu w tym samym oknie.
- Rozszerzono logi INFO o potwierdzenia HA i oczekiwane oraz odczytane wartości kontroli po 5 minutach. DEBUG pokazuje także odczyty podczas oczekiwania na zapis.

## 1.2.1

- Naprawiono brak blokady ładowania nocnego w soboty, niedziele i polskie święta ustawowe.
- Oba segmenty sprawdzają bieżącą datę lokalną przy ocenie i odtwarzaniu aktywnej sesji po restarcie.
- Wejście w dzień wolny przerywa aktywne ładowanie przez pełny reset. Blokada działa również przy niedostępnym SOC i prognozie.
- Zegar planuje ocenę na północ, aby zatrzymać sesję bez czekania na pełny interwał odczytu.

## 1.2.0

- Dodano opcjonalny warunek prognozy produkcji dla rozpoczęcia ładowania nocnego.
- Dodano przełącznik funkcji w konfiguracji i opcjonalną encję prognozy energii w kWh.
- Włączenie funkcji tworzy dodatkowy suwak progu produkcji 1-100 kWh, z zapisem wartości po restarcie.
- Prognoza równa progowi lub wyższa blokuje start nocny. Brak poprawnej prognozy pozostawia standardowe progi SOC.
- Warunek nie przerywa rozpoczętego ładowania i nie dotyczy ładowania dziennego. Logi pokazują prognozę, próg i wynik warunku.

## 1.1.1

- `Prog5 Time` jest sprawdzany przy starcie i dopiero po zmianie oczekiwanej wartości sezonowej.
- Chwilowy stan `unavailable` przed zapisem nie powoduje niepotrzebnej zmiany `Prog5 Time`.
- Odczyt kontrolny po zapisie jest ponawiany przez konfigurowalny czas, bez ponawiania samego zapisu.

## 1.1.0

- Osiem suwaków SOC: osobne progi i cele dla lata i zimy, niezależnie dla ładowania nocnego i dziennego.
- Automatyczny wybór zestawu suwaków według bieżącego sezonu.
- Migracja czterech ustawień wersji 1.0.0 do obu sezonów.
- Usuwanie czterech nieaktualnych encji MQTT po aktualizacji.
- Czytelna lista wszystkich nieistniejących identyfikatorów encji podczas uruchamiania.

## 1.0.0

- Niezależne ładowanie nocne przez Prog1 i dzienne przez Prog4.
- Cztery suwaki SOC i dwa trwałe przełączniki MQTT.
- Dwa sensory czasu bez powielania istniejącego SOC.
- Twarde końce 06:55, 18:55 latem i 15:55 zimą.
- Automatyczna sezonowa synchronizacja Prog5 Time.
- Pełny reset Prog1-Prog6 z wyłączeniem Grid Charge w pierwszym kroku.
- Odczyt kontrolny po każdym zapisie i bezpieczne odzyskiwanie po restarcie.
