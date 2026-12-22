# Deadlock Coach

Lekki desktopowy program w Pythonie, który analizuje mecze, wyłapuje powtarzalne nawyki i podaje prosty plan itemów dla wybranego bohatera. Interfejs jest po polsku, ma zakładki **Analiza**, **Przedmioty**, **Wskazówki** i **Ustawienia** oraz zapisuje wybrane ustawienia lokalnie.

## Uruchomienie

Gotowy program dla Windows:

```powershell
.\dist\DeadlockCoach-Updated.exe
```

Nie trzeba wtedy instalować Pythona ani dodatkowych pakietów.

Wymagany jest Python 3.11+ z Tkinterem (na Windows jest zwykle dołączony do instalacji Pythona). Zainstaluj zależności:

```powershell
py -3.11 -m pip install -r requirements.txt
py -3.11 app.py
```

Jeśli używasz nowszej wersji Pythona, zamień `-3.11` na jej numer.

Wpisz SteamID3 lub SteamID64 albo kliknij **Pobierz ID ze Steam**. Automatyczne wykrywanie działa, gdy Steam jest uruchomiony i zalogowany. Vanity URL typu `steamcommunity.com/id/nazwa` nie zawiera numerycznego ID.

W zakładce **Ustawienia** można dodatkowo wybrać zakres historii, ulubionych bohaterów, cel treningowy oraz folder z lokalnymi plikami JSON. Opcja **Wszystkie** pobiera pełną historię dostępną przez API; szczegółowe dane zakupów i zgonów pobierane są maksymalnie dla 100 najnowszych meczów. Ustawienia zapisują się w `%APPDATA%\DeadlockCoach\settings.json`; identyfikator Steam jest zapisywany tylko po użyciu przycisku **Zapisz ustawienia**.

## Źródła danych i bezpieczeństwo

- Mecze i metę pobiera publiczne [Deadlock API](https://api.deadlock-api.com/).
- Przycisk wykrywania odczytuje wyłącznie `ActiveUser` z klucza `HKCU\Software\Valve\Steam\ActiveProcess` — nie otwiera plików logowania Steam.
- Opcjonalny import przyjmuje pliki `.json` z danymi meczów w formacie API. Program czyta wyłącznie pliki JSON w folderze wybranym przez użytkownika (maks. 100 plików po maks. 20 MB każdy).
- Program **nie** czyta pamięci procesu Deadlock, nie wstrzykuje kodu, nie steruje grą, nie wykrywa aktywnego meczu i nie analizuje replayów `.dem`.

Nie mogę zagwarantować decyzji Valve ani zgodności każdego zewnętrznego narzędzia z przyszłymi zmianami zasad. Dlatego Coach celowo nie ingeruje w działającą grę. Lokalny import wymaga wcześniej dostępnego pliku JSON z danymi meczu.

## Co analizuje

- Pobiera historię i dane meczów z publicznego [Deadlock API](https://api.deadlock-api.com/).
- Domyślnie wybiera najczęściej granego bohatera, a jeśli ustawisz ulubionych — najpierw szuka ich w pobranej próbce.
- Porównuje mediany zgonów i farmienia w wygranych oraz porażkach; wskazówki zawierają konkretne cele na następną grę, a nie tylko porady po przekroczeniu wysokiego progu.
- Opcjonalny trener AI w zakładce **Wskazówki** analizuje też K/D/A, farmę, tempo zdobywania dusz i czasy itemów. W **Ustawieniach** można wybrać bezpłatny [OpenRouter Free Models Router](https://openrouter.ai/docs/guides/routing/routers/free-router) (`openrouter/free`) albo Microsoft Copilot SDK.
- Własny [klucz OpenRouter](https://openrouter.ai/keys) wpisuje się w **Ustawieniach**; pozostaje w pamięci aplikacji i nie zapisuje się do pliku. Statystyki są wysyłane dopiero po zaznaczeniu zgody i kliknięciu przycisku. Przekazywane są zagregowane dane maksymalnie 50 najnowszych gier wybranego bohatera — bez SteamID, nazwy profilu, ID meczów i dat.
- Żądania wymuszają dostawców ZDR (zerowe przechowywanie danych) i nie mają płatnych fallbacków ([polityka danych](https://openrouter.ai/docs/guides/privacy/data-collection)). Jeśli darmowy model ZDR jest niedostępny, analiza kończy się błędem zamiast zmieniać dostawcę lub model. Darmowe modele i limity mogą się zmieniać.
- Microsoft Copilot SDK wymaga osobnego logowania przez GitHub Copilot CLI albo obsługiwane poświadczenia GitHub CLI. Coach używa katalogu `~\.copilot` użytkownika (w Windows: `%USERPROFILE%\.copilot`) i systemowego magazynu poświadczeń do logowania; nie przechowuje tokenu samodzielnie. Nie łączy się z tą rozmową ani logowaniem do Copilot Chat w VS Code. Żądanie wysyła wyłącznie po zaznaczeniu zgody i kliknięciu przycisku, korzysta z limitu planu Copilot, a w SDK ma wyłączone narzędzia, dostęp do plików, instrukcje użytkownika, rozszerzenia, MCP i telemetrię sesji. Pierwsze użycie pobiera lokalny runtime SDK; żadna analiza nie uruchamia się automatycznie.
- Pokazuje kilka itemów z dodatnim, wiarygodnym sygnałem w statystykach obecnej mety.
- Zakładka **Przedmioty** pokazuje po lewej Twoje zakupy, a po prawej propozycje mety. Duże czasy zakupu, krótkie porównania, koszt i liczba itemów ułatwiają szybkie skanowanie builda.
- Kółko myszy przewija oba panele. Kliknięcie ikony pokazuje przypiętą kartę efektów, która znika po odsunięciu kursora. Karta zawiera polski skrót statystyk z API, nie kopię oficjalnego tekstu gry.
- Własne czasy zakupów i zgony są dostępne maksymalnie dla 100 najnowszych gier.
- Zakładka **Wskazówki** pokazuje proste, priorytetyzowane obserwacje dotyczące gry.
- **Postęp** na karcie Analiza porównuje medianę zgonów i farmy oraz odsetek wygranych z 5 ostatnich meczów z poprzednimi 5. Kolor pokazuje kierunek zmiany, nie gwarancję przyczyny; porównanie pojawia się od 10 gier.
- Przycisk **Eksportuj CSV** zapisuje statystyki widocznego bohatera do arkusza zgodnego z Excelem. Plik zawiera wyniki, farmę, dusze/min i zgony przed 10:00, ale nie zawiera SteamID ani ID meczów.
- Dokładny cel zakupu wylicza jako medianę z własnych wygranych. Jeśli nie ma wystarczających danych osobistych, pokazuje orientacyjne okno zakupu z mety.

Statlocker w swojej dokumentacji odsyła po historię meczów i statystyki mety do Deadlock API. Jego własne endpointy wymagają klucza, dlatego Coach korzysta z publicznego Deadlock API. SteamID zapisuje się lokalnie tylko po użyciu przycisku „Zapisz ustawienia”.

Porady opisują korelacje w małej próbce, a nie gwarantowaną przyczynę wygranej. Meta i jej statystyki zależą od aktualnie dostępnych danych API. To samodzielny program desktopowy, nie nakładka w grze.

## Testy

```powershell
py -3.11 -m unittest discover -s tests
```

## Ponowne budowanie pliku EXE

W Pythonie 3.11+ po instalacji zależności oraz PyInstaller:

```powershell
py -3.11 -m pip install -r requirements.txt pyinstaller
py -3.11 -m PyInstaller --onefile --windowed --name DeadlockCoach-Updated app.py
```

Plik wynikowy pojawi się w `dist\DeadlockCoach-Updated.exe`.
