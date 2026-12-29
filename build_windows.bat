@echo off
setlocal
echo === Budowanie jednoplikowej wersji WINDOWS (czytacz.exe) ===
python -m pip install --upgrade pip
python -m pip install -r requirements.txt pyinstaller
python -m PyInstaller --onefile --name czytacz --collect-all piper czytacz.py
echo.
echo Gotowe! Plik znajduje sie w: dist\czytacz.exe
echo Przyklad: dist\czytacz.exe ksiazka.pdf --model pl-gosia --mode live
pause
