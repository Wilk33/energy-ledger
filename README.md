# Energy Ledger i Battery Charge Controller

Repozytorium zawiera dwie niezależne aplikacje Home Assistant OS:

- **Energy Ledger** - magazyn wirtualny prosumenta i bieżący koszt energii TAURON G13.
- **Battery Charge Controller** - automatyczne ładowanie baterii Deye w taryfach TAURON G11, G12, G12w i G13 lub według własnych godzin. Zobacz [ustawienia sterownika](battery-charge-controller/DOCS.md).

## Energy Ledger

Energy Ledger to aplikacja Home Assistant OS prowadząca na żywo magazyn wirtualny prosumenta i szacowany koszt energii w taryfie TAURON G13. Nie ma Ingressu ani własnego panelu. Konfiguracja znajduje się w ustawieniach aplikacji, a wyniki pojawiają się jako encje MQTT Discovery.

## Wersja 1.2.0

Rozliczenie strefowe najpierw kompensuje import eksportem tej samej strefy.
Nadwyżka pokrywa pozostałe strefy według malejącej stawki dystrybucji.
Od października profil fakturowy uwzględnia abonament 0 zł i stałą sieciową
10,86 zł netto. Raport porównania: [październik 2026](docs/october-2026-reconciliation.md).

- odczytuje historię dwóch encji całkowitych z Home Assistant REST API,
- po starcie subskrybuje `state_changed` przez Home Assistant WebSocket API,
- liczy `magazyn += eksport * opust - import`,
- obsługuje opust 80% albo 70%,
- klasyfikuje import do stref G13 w `Europe/Warsaw`, także w weekendy i polskie święta,
- pokazuje zmieniający się koszt niedoboru w trakcie miesiąca,
- przenosi dodatni magazyn na kolejny miesiąc,
- zamyka ujemny magazyn i koszt na końcu miesiąca, po czym zaczyna następny miesiąc od zera,
- stosuje ręczną korektę tylko raz i zeruje ustawienie po trwałym zapisaniu korekty,
- pobiera wersjonowany katalog taryfy przy uruchomieniu i co 6 godzin i zachowuje ostatnią poprawną kopię,
- pozwala całkowicie zastąpić taryfę ręcznie,
- publikuje stan, koszty, import strefowy i diagnostykę przez MQTT Discovery.
- rozdziela opłatę jakościową od opłat OZE i kogeneracyjnej zgodnie z fakturą za wrzesień 2026,
- nalicza OZE i kogenerację od całego importu, także od energii później pokrytej opustem,
- publikuje wartości brutto zgodne ze sposobem naliczania i zaokrąglania faktury,
- zachowuje dotychczasowe identyfikatory encji brutto.

## Instalacja

1. W Home Assistant przejdź do Ustawienia - Aplikacje - Sklep z aplikacjami.
2. Dodaj repozytorium `https://github.com/Wilk33/energy-ledger`.
3. Zainstaluj Energy Ledger.
4. W ustawieniach wskaż encję całkowitego importu i całkowitego eksportu. Nie wybieraj encji dziennych.
5. Sprawdź opust, ceny, opłatę mocową i inne opłaty zależne od swojej umowy.
6. Uruchom aplikację i sprawdź jej dziennik.

Wymagana jest działająca integracja MQTT w Home Assistant. Aplikacja pobiera adres i dane logowania brokera z usługi MQTT Supervisora.

## Korekta magazynu

Pole `balance_correction_kwh` jest poleceniem jednorazowym:

- wartość dodatnia dodaje nadwyżkę,
- wartość ujemna dodaje niedobór,
- aplikacja najpierw zapisuje zmieniony stan,
- potem ustawia tę opcję z powrotem na `0` przez Supervisor API,
- awaria pomiędzy tymi operacjami nie powoduje ponownego naliczenia korekty.

Przy pierwszym uruchomieniu aplikacja odtwarza bieżący miesiąc z historii Home Assistant. Korektą należy wprowadzić stan magazynu sprzed początku tego miesiąca, najlepiej zgodny z ostatnim rozliczeniem lub własnym, zweryfikowanym zapisem.

## Taryfa i ceny

Historyczny wpis `tauron-g13-2026-invoice-verified` obowiązuje od 1 lutego do 31 grudnia 2026 r. Stawki zostały potwierdzone fakturą TAURON wystawioną 2 października 2026 r. za wrzesień 2026 r. Katalog zawiera wartości netto i VAT 23%:

- ceny sprzedaży energii TAURON Sprzedaż G13,
- stawki zmienne dystrybucji G13,
- opłatę jakościową naliczaną od energii pozostałej po rozliczeniu opustu,
- opłaty OZE i kogeneracyjną naliczane od całego importu,
- stałą opłatę sieciową dla układu trójfazowego i abonament miesięczny.

Domyślne `additional_fixed_monthly=29.5815` odpowiada opłacie mocowej brutto 24,05 zł netto z faktury. Zmień je zgodnie z własnym progiem i umową. Opłatę handlową lub inne stałe składniki także można dodać w tym polu.

Jeżeli masz ofertę handlową albo inną cenę niż taryfa regulowana, włącz `manual_prices_enabled` i wpisz wszystkie stawki brutto. W tym trybie katalog automatyczny nie wpływa na koszt.

Katalog jest pobierany wyłącznie przez HTTPS, ma limit rozmiaru i jest sprawdzany przed atomową podmianą. Błąd pobierania lub walidacji pozostawia poprzednią poprawną wersję.

## Sposób przypisywania kosztu

Import i eksport są sumowane osobno w strefach G13. Eksport po opuście pokrywa najpierw import tej samej strefy w miesiącu. Nadwyżka i dostępny magazyn pokrywają pozostałe niedobory według malejącej stawki zmiennej dystrybucji. Koszt jest przeliczany po każdym przyroście, niezależnie od kolejności importu i eksportu.

Starszy stan nie zawiera eksportu strefowego. Aplikacja próbuje odtworzyć go z historii HA i sprawdza zgodność z zapisanym eksportem. Niepełna historia powoduje oznaczenie `legacy-zone-estimate`; nowy miesiąc rozpoczyna pełne rozliczenie strefowe. Zamknięte miesiące pozostają zapisane bez zmian.

Opłaty OZE i kogeneracyjna są liczone od całej energii pobranej z sieci. Nie maleją po późniejszym eksporcie. Wartości netto i VAT są wewnętrznie zaokrąglane dla każdej pozycji oraz strefy tak jak na fakturze, a publikowany koszt brutto jest ich sumą.

Wynik jest bieżącym oszacowaniem. Faktura operatora może różnić się przez zaokrąglenia, korekty odczytów, dodatkowe pozycje umowne albo inny sposób przypisania energii do stref. Historia zamkniętych miesięcy znajduje się w trwałym pliku stanu aplikacji.

## Encje MQTT

Aplikacja tworzy między innymi:

- Magazyn wirtualny,
- Niepokryta energia,
- Koszt zmienny brutto,
- Opłaty od pełnego importu brutto,
- Opłaty stałe brutto,
- Szacowana kwota brutto,
- Szacowana kwota do zapłaty za poprzedni miesiąc,
- Import i eksport w miesiącu,
- Import w trzech strefach G13,
- Wersja taryfy,
- Jakość danych,
- Ostatnia aktualizacja.

Kwota za poprzedni miesiąc to zapisane przy zamknięciu koszty zmienne i stałe brutto.
Uwzględnia również zapisaną ręczną korektę rachunku `monthly_bill_correction_pln`.
Dotyczy dokładnie poprzedniego miesiąca kalendarzowego w Europe/Warsaw. Atrybuty
podają okres i oba składniki kosztu. Brak zamknięcia oznacza niedostępność encji,
nie 0 zł. Zapisane starszym algorytmem zamknięcie zachowuje swoją dawną kwotę;
nowa encja nie koryguje historycznych rachunków ani nie uwzględnia wpłat i nadpłat.

Ustawienie „Stała korekta rachunku brutto” dodaje wskazaną kwotę PLN do końcowego
wyniku każdego miesiąca, bez dodatkowego VAT. Domyślnie puste pole oznacza 0 zł.
Wartość może być dodatnia lub ujemna; nie kumuluje się przy kolejnych odczytach.
Po zmianie zapisz konfigurację i zrestartuj dodatek. Wcześniejsze zamknięcia
zachowują poprzednio zapisaną korektę.

## Źródła

- [Komunikacja aplikacji Home Assistant z Core, Supervisorem i MQTT](https://developers.home-assistant.io/docs/apps/communication/)
- [Home Assistant REST API - historia encji](https://developers.home-assistant.io/docs/api/rest/)
- [Home Assistant WebSocket API](https://developers.home-assistant.io/docs/api/websocket/)
- [Home Assistant MQTT Discovery](https://www.home-assistant.io/integrations/mqtt)
- [TAURON Dystrybucja - taryfa 2026 i stawki brutto](https://www.tauron-dystrybucja.pl/uslugi-dystrybucyjne/dokumenty-do-pobrania)
- [URE - taryfa TAURON Sprzedaż na 2026 rok](https://bip.ure.gov.pl/download/3/20340/TauronSprzedaz.pdf)
- [Ministerstwo Finansów - stawka akcyzy na energię elektryczną w 2026 roku](https://www.podatki.gov.pl/akcyza/stawki-podatkowe)
- [Państwowa Inspekcja Pracy - Wigilia jako dzień wolny od pracy od 2025 roku](https://www.pip.gov.pl/dla-pracodawcow/pytania-i-odpowiedzi/czy-od-2025-roku-wigilia-jest-dniem-wolnym-od-pracy-i-czy-pracodawca-moze-polecic-mi-prace-we-wszystkie-niedziele-handlowe-w-grudniu?tmpl=pdf)

## Rozwój i testy

```text
python -m unittest discover -s tests -v
```

Szczegółowa specyfikacja znajduje się w `docs/specs/2026-09-22-energy-ledger-v1.md`.
