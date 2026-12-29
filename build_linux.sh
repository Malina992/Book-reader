#!/usr/bin/env bash
set -euo pipefail

echo "=== Budowanie jednoplikowej wersji LINUX (czytacz) ==="
python3 -m pip install --upgrade pip
python3 -m pip install -r requirements.txt pyinstaller
python3 -m PyInstaller --onefile --name czytacz --collect-all piper czytacz.py

echo ""
echo "Gotowe! Plik znajduje sie w: dist/czytacz"
echo "Przyklad: ./dist/czytacz ksiazka.pdf --model pl-gosia --mode live"
