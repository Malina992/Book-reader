# Czytacz książek (AI TTS lokalnie, Windows + Linux)

Jednoplikowy czytnik ebooków (`czytacz.py`) obsługujący **PDF, EPUB, FB2, HTML, TXT i MD** z lokalną syntezą mowy AI (**Piper TTS** / ONNX).

Program działa identycznie na **Windows** i **Linux** i korzysta z **tych samych plików modeli ONNX** (katalog `models/`).

## Dostępne modele (wszystkie lekkie, ~63 MB każdy)

| Klucz | Język | Płeć | Model | Opis |
| :--- | :--- | :--- | :--- | :--- |
| `pl-gosia` | PL | kobieta | `pl_PL-gosia-medium` | Domyślny, wyraźny głos kobiecy |
| `pl-darkman` | PL | mężczyzna | `pl_PL-darkman-medium` | Niski, spokojny głos męski |
| `pl-mc_speech` | PL | mężczyzna | `pl_PL-mc_speech-medium` | Neutralny głos męski |
| `en-lessac` | EN-US | kobieta | `en_US-lessac-medium` | Bardzo dobry do książek |
| `en-amy` | EN-US | kobieta | `en_US-amy-medium` | Lekki i szybki |
| `en-ryan` | EN-US | mężczyzna | `en_US-ryan-medium` | Radiowy głos męski |
| `en-alba` | EN-GB | kobieta | `en_GB-alba-medium` | Brytyjski głos kobiecy |
| `en-alan` | EN-GB | mężczyzna | `en_GB-alan-medium` | Brytyjski głos męski |

Modele pobierają się **automatycznie przy pierwszym użyciu** do folderu `./models/` (obok skryptu lub pliku wykonywalnego) i potem działają w 100% offline.

## Uruchomienie z jednego pliku (Windows i Linux)

Najpierw zainstaluj zależności:

```bash
pip install -r requirements.txt
```

Następnie uruchamiaj **jedną komendą z argumentem**:

```bash
# Podstawowe (domyślnie: pl-gosia, tryb na żywo)
python czytacz.py ksiazka.pdf

# Wybór modelu i trybu na żywo (streaming w tle)
python czytacz.py ksiazka.epub --model pl-darkman --mode live

# Najpierw przetwórz całość do pliku WAV, potem odtwórz
python czytacz.py ksiazka.pdf --model pl-gosia --mode render --out audiobook.wav

# Tylko zapisz WAV bez odtwarzania
python czytacz.py book.pdf --model en-ryan --mode render --no-play

# Wybrane strony PDF i szybsze czytanie
python czytacz.py ksiazka.pdf --from-page 1 --to-page 5 --speed 1.15

# Lista modeli i status pobrania
python czytacz.py --list-models

# Wcześniejsze pobranie modelu pod tryb offline
python czytacz.py --download-model pl-gosia
```

Na Linuxie możesz też użyć `python3` oraz opcjonalnie zainstalować `alsa-utils` (`aplay`) lub `pulseaudio-utils` (`paplay`) jako zapasowy odtwarzacz audio.

## Wersja binarna (jeden plik `.exe` / binarka Linux)

- **Windows**: uruchom `build_windows.bat` -> powstanie `dist\czytacz.exe`:
  ```bat
  dist\czytacz.exe ksiazka.pdf --model pl-gosia --mode live
  ```
- **Linux**: uruchom `chmod +x build_linux.sh && ./build_linux.sh` -> powstanie `dist/czytacz`:
  ```bash
  ./dist/czytacz ksiazka.pdf --model pl-gosia --mode live
  ```

Pliki modeli z katalogu `models/` (`.onnx` oraz `.onnx.json`) możesz po prostu skopiować między Windows i Linux — są identyczne dla obu systemów.
