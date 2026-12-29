#!/usr/bin/env python3
"""
czytacz.py - Lokalny czytnik książek (PDF, EPUB, FB2, HTML, TXT, MD) z AI TTS (Piper).

Jednoplikowy program działający identycznie na Windows i Linux z tymi samymi
modelami ONNX (Piper TTS). Uruchamianie jedną komendą z argumentem:

  python czytacz.py ksiazka.pdf
  python czytacz.py ksiazka.epub --model pl-darkman --mode live
  python czytacz.py book.pdf --model en-ryan --mode render --out book.wav
  python czytacz.py --list-models
"""

from __future__ import annotations

import argparse
import html.parser
import os
import platform
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
import wave
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple


# ---------------------------------------------------------------------------
# Katalog lekkich modeli Piper TTS (wspólne dla Windows i Linux, ~60 MB każdy)
# ---------------------------------------------------------------------------

HF_BASE = "https://huggingface.co/rhasspy/piper-voices/resolve/main"


@dataclass(frozen=True)
class VoiceModel:
    key: str
    lang: str
    gender: str
    voice_name: str
    hf_path: str
    size_mb: int
    description: str

    @property
    def onnx_filename(self) -> str:
        return f"{self.voice_name}.onnx"

    @property
    def json_filename(self) -> str:
        return f"{self.voice_name}.onnx.json"

    @property
    def onnx_url(self) -> str:
        return f"{HF_BASE}/{self.hf_path}/{self.onnx_filename}"

    @property
    def json_url(self) -> str:
        return f"{HF_BASE}/{self.hf_path}/{self.json_filename}"


VOICE_MODELS: Dict[str, VoiceModel] = {
    # Polski
    "pl-gosia": VoiceModel(
        key="pl-gosia",
        lang="PL",
        gender="kobieta",
        voice_name="pl_PL-gosia-medium",
        hf_path="pl/pl_PL/gosia/medium",
        size_mb=63,
        description="Polski głos kobiecy (Gosia, wyraźny i naturalny)",
    ),
    "pl-darkman": VoiceModel(
        key="pl-darkman",
        lang="PL",
        gender="mężczyzna",
        voice_name="pl_PL-darkman-medium",
        hf_path="pl/pl_PL/darkman/medium",
        size_mb=63,
        description="Polski głos męski (Darkman, niski i spokojny)",
    ),
    "pl-mc_speech": VoiceModel(
        key="pl-mc_speech",
        lang="PL",
        gender="mężczyzna",
        voice_name="pl_PL-mc_speech-medium",
        hf_path="pl/pl_PL/mc_speech/medium",
        size_mb=63,
        description="Polski głos męski (MC Speech, neutralny)",
    ),
    # Angielski (US / GB)
    "en-lessac": VoiceModel(
        key="en-lessac",
        lang="EN-US",
        gender="kobieta",
        voice_name="en_US-lessac-medium",
        hf_path="en/en_US/lessac/medium",
        size_mb=63,
        description="Angielski (US) głos kobiecy (Lessac, świetny do książek)",
    ),
    "en-amy": VoiceModel(
        key="en-amy",
        lang="EN-US",
        gender="kobieta",
        voice_name="en_US-amy-medium",
        hf_path="en/en_US/amy/medium",
        size_mb=63,
        description="Angielski (US) głos kobiecy (Amy, lekki i szybki)",
    ),
    "en-ryan": VoiceModel(
        key="en-ryan",
        lang="EN-US",
        gender="mężczyzna",
        voice_name="en_US-ryan-medium",
        hf_path="en/en_US/ryan/medium",
        size_mb=63,
        description="Angielski (US) głos męski (Ryan, radiowy)",
    ),
    "en-alba": VoiceModel(
        key="en-alba",
        lang="EN-GB",
        gender="kobieta",
        voice_name="en_GB-alba-medium",
        hf_path="en/en_GB/alba/medium",
        size_mb=63,
        description="Angielski (UK) głos kobiecy (Alba)",
    ),
    "en-alan": VoiceModel(
        key="en-alan",
        lang="EN-GB",
        gender="mężczyzna",
        voice_name="en_GB-alan-medium",
        hf_path="en/en_GB/alan/medium",
        size_mb=63,
        description="Angielski (UK) głos męski (Alan)",
    ),
}

DEFAULT_MODEL = "pl-gosia"


# ---------------------------------------------------------------------------
# Narzędzia pomocnicze
# ---------------------------------------------------------------------------

def default_models_dir() -> Path:
    """Zwraca katalog na modele (obok pliku exe/skryptu)."""
    if getattr(sys, "frozen", False):
        base = Path(sys.executable).resolve().parent
    else:
        base = Path(__file__).resolve().parent
    return base / "models"


def format_size(num_bytes: int) -> str:
    return f"{num_bytes / (1024 * 1024):.1f} MB"


def download_file(url: str, dest: Path, label: str) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")

    def _progress(block_num: int, block_size: int, total_size: int) -> None:
        downloaded = block_num * block_size
        if total_size > 0:
            pct = min(100.0, downloaded * 100.0 / total_size)
            bar_len = 28
            filled = int(bar_len * pct / 100.0)
            bar = "#" * filled + "-" * (bar_len - filled)
            sys.stdout.write(
                f"\r  Pobieranie {label}: [{bar}] {pct:5.1f}% ({format_size(min(downloaded, total_size))}/{format_size(total_size)})"
            )
            sys.stdout.flush()
        else:
            sys.stdout.write(f"\r  Pobieranie {label}: {format_size(downloaded)}")
            sys.stdout.flush()

    try:
        urllib.request.urlretrieve(url, tmp, reporthook=_progress)
        sys.stdout.write("\n")
        tmp.replace(dest)
    except urllib.error.URLError as exc:
        if tmp.exists():
            tmp.unlink(missing_ok=True)
        raise RuntimeError(f"Nie udało się pobrać {url}: {exc}") from exc


def ensure_model_downloaded(model: VoiceModel, models_dir: Path) -> Tuple[Path, Path]:
    onnx_path = models_dir / model.onnx_filename
    json_path = models_dir / model.json_filename

    if not onnx_path.exists():
        print(f"Model '{model.key}' nie jest jeszcze pobrany. Pobieranie do: {models_dir}")
        download_file(model.onnx_url, onnx_path, model.onnx_filename)
    if not json_path.exists():
        download_file(model.json_url, json_path, model.json_filename)

    return onnx_path, json_path


def print_models_table(models_dir: Path) -> None:
    print(f"\nDostępne lokalne modele Piper TTS (katalog: {models_dir}):\n")
    print(f"{'Klucz':<14} {'Język':<7} {'Płeć':<11} {'Rozmiar':<9} {'Status':<10} Opis")
    print("-" * 88)
    for m in VOICE_MODELS.values():
        installed = (models_dir / m.onnx_filename).exists() and (models_dir / m.json_filename).exists()
        status = "pobrany" if installed else "do pobrania"
        print(f"{m.key:<14} {m.lang:<7} {m.gender:<11} ~{m.size_mb:<2} MB   {status:<11} {m.description}")
    print("\nPrzykłady użycia:")
    print("  python czytacz.py ksiazka.pdf --model pl-gosia --mode live")
    print("  python czytacz.py ksiazka.epub --model pl-darkman --mode render --out audiobook.wav")
    print("  python czytacz.py book.pdf --model en-ryan --mode live\n")


# ---------------------------------------------------------------------------
# Ekstrakcja tekstu z formatów ebookowych (PDF, EPUB, FB2, HTML, TXT, MD)
# ---------------------------------------------------------------------------

class _HTMLTextExtractor(html.parser.HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self._skip = False
        self._parts: List[str] = []

    def handle_starttag(self, tag: str, attrs: list) -> None:
        if tag in {"script", "style", "head", "nav"}:
            self._skip = True
        elif tag in {"p", "br", "div", "h1", "h2", "h3", "h4", "li", "tr", "blockquote"}:
            self._parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in {"script", "style", "head", "nav"}:
            self._skip = False
        elif tag in {"p", "div", "h1", "h2", "h3", "h4", "li", "blockquote"}:
            self._parts.append("\n")

    def handle_data(self, data: str) -> None:
        if not self._skip:
            self._parts.append(data)

    def get_text(self) -> str:
        return "".join(self._parts)


def strip_html(raw_html: str) -> str:
    parser = _HTMLTextExtractor()
    parser.feed(raw_html)
    return parser.get_text()


def read_text_with_fallback(data: bytes) -> str:
    for enc in ("utf-8-sig", "utf-8", "cp1250", "iso-8859-2", "latin-1"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def extract_pdf(path: Path, page_from: Optional[int], page_to: Optional[int]) -> str:
    try:
        from pypdf import PdfReader
    except ImportError as exc:
        raise RuntimeError(
            "Brak biblioteki 'pypdf' potrzebnej do czytania PDF. Zainstaluj: pip install pypdf"
        ) from exc

    reader = PdfReader(str(path))
    total = len(reader.pages)
    start = max(1, page_from) - 1 if page_from else 0
    end = min(total, page_to) if page_to else total

    chunks: List[str] = []
    for idx in range(start, end):
        text = reader.pages[idx].extract_text() or ""
        if text.strip():
            chunks.append(text)
    print(f"PDF: wczytano strony {start + 1}-{end} z {total}.")
    return "\n\n".join(chunks)


def extract_epub(path: Path) -> str:
    parts: List[str] = []
    with zipfile.ZipFile(path, "r") as zf:
        names = set(zf.namelist())
        ordered_files: List[str] = []

        # Spróbuj odczytać kolejność rozdziałów z OPF
        container_path = "META-INF/container.xml"
        if container_path in names:
            try:
                container_xml = ET.fromstring(zf.read(container_path))
                rootfile = container_xml.find(".//{*}rootfile")
                if rootfile is not None and rootfile.attrib.get("full-path") in names:
                    opf_path = rootfile.attrib["full-path"]
                    opf_dir = str(Path(opf_path).parent).replace("\\", "/")
                    if opf_dir == ".":
                        opf_dir = ""
                    opf_xml = ET.fromstring(zf.read(opf_path))
                    manifest = {
                        item.attrib["id"]: item.attrib["href"]
                        for item in opf_xml.findall(".//{*}manifest/{*}item")
                        if "id" in item.attrib and "href" in item.attrib
                    }
                    for itemref in opf_xml.findall(".//{*}spine/{*}itemref"):
                        idref = itemref.attrib.get("idref")
                        href = manifest.get(idref)
                        if not href:
                            continue
                        full = f"{opf_dir}/{href}".lstrip("/")
                        if full in names:
                            ordered_files.append(full)
            except ET.ParseError:
                pass

        if not ordered_files:
            ordered_files = sorted(
                n for n in names if n.lower().endswith((".xhtml", ".html", ".htm"))
            )

        for name in ordered_files:
            raw = read_text_with_fallback(zf.read(name))
            text = strip_html(raw).strip()
            if text:
                parts.append(text)

    print(f"EPUB: wczytano {len(parts)} sekcji.")
    return "\n\n".join(parts)


def extract_fb2(path: Path) -> str:
    raw = read_text_with_fallback(path.read_bytes())
    try:
        root = ET.fromstring(raw)
    except ET.ParseError:
        return strip_html(raw)

    parts: List[str] = []
    for body in root.findall(".//{*}body"):
        for elem in body.iter():
            tag = elem.tag.split("}")[-1]
            if tag in {"p", "v", "subtitle", "title"} and elem.text:
                parts.append("".join(elem.itertext()).strip())
    return "\n\n".join(p for p in parts if p)


def extract_book_text(path: Path, page_from: Optional[int], page_to: Optional[int]) -> str:
    if not path.exists():
        raise FileNotFoundError(f"Nie znaleziono pliku: {path}")

    ext = path.suffix.lower()
    if ext == ".pdf":
        return extract_pdf(path, page_from, page_to)
    if ext == ".epub":
        return extract_epub(path)
    if ext == ".fb2":
        return extract_fb2(path)
    if ext in {".html", ".htm"}:
        return strip_html(read_text_with_fallback(path.read_bytes()))
    if ext in {".txt", ".md", ".log", ".csv", ".rtf"}:
        return read_text_with_fallback(path.read_bytes())

    raise ValueError(
        f"Nieobsługiwany format '{ext}'. Obsługiwane: .pdf, .epub, .fb2, .html, .htm, .txt, .md"
    )


# ---------------------------------------------------------------------------
# Czyszczenie i podział tekstu na zdania / fragmenty
# ---------------------------------------------------------------------------

def clean_text(text: str) -> str:
    # Usuń dzielenie wyrazów na końcach wierszy (częste w PDF)
    text = re.sub(r"-\s*\n\s*", "", text)
    # Zamień pojedyncze entery na spacje, zachowaj akapity
    text = re.sub(r"\r\n", "\n", text)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    text = re.sub(r"(?<!\n)\n(?!\n)", " ", text)
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def split_into_chunks(text: str, max_chars: int = 320) -> List[str]:
    """Dzieli tekst na naturalne zdania/fragmenty idealne do streamingu TTS."""
    sentences = re.split(r"(?<=[.!?…])\s+", text)
    chunks: List[str] = []
    current = ""

    for sent in sentences:
        sent = sent.strip()
        if not sent:
            continue
        if len(sent) > max_chars:
            if current:
                chunks.append(current)
                current = ""
            # Podziel bardzo długie zdanie na przecinkach lub spacjach
            subparts = re.split(r"(?<=[,;:])\s+", sent)
            buf = ""
            for part in subparts:
                if len(buf) + len(part) + 1 <= max_chars:
                    buf = f"{buf} {part}".strip()
                else:
                    if buf:
                        chunks.append(buf)
                    buf = part
            if buf:
                chunks.append(buf)
        elif len(current) + len(sent) + 1 <= max_chars:
            current = f"{current} {sent}".strip()
        else:
            if current:
                chunks.append(current)
            current = sent

    if current:
        chunks.append(current)
    return chunks


# ---------------------------------------------------------------------------
# Odtwarzanie audio (Windows + Linux)
# ---------------------------------------------------------------------------

def play_wav_file(wav_path: Path) -> None:
    """Odtwarza plik WAV niezależnie od systemu operacyjnego."""
    try:
        import numpy as np
        import sounddevice as sd

        with wave.open(str(wav_path), "rb") as wf:
            sample_rate = wf.getframerate()
            channels = wf.getnchannels()
            sample_width = wf.getsampwidth()
            frames = wf.readframes(wf.getnframes())

        if sample_width == 2:
            audio = np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32768.0
        elif sample_width == 4:
            audio = np.frombuffer(frames, dtype=np.int32).astype(np.float32) / 2147483648.0
        else:
            audio = (np.frombuffer(frames, dtype=np.uint8).astype(np.float32) - 128.0) / 128.0

        if channels > 1:
            audio = audio.reshape(-1, channels)

        sd.play(audio, samplerate=sample_rate)
        sd.wait()
        return
    except ImportError:
        pass
    except Exception as exc:
        print(f"[Ostrzeżenie] sounddevice nie zadziałało ({exc}), używam fallbacku systemowego.")

    system = platform.system().lower()
    if system == "windows":
        import winsound

        winsound.PlaySound(str(wav_path), winsound.SND_FILENAME)
        return

    for player in ("paplay", "aplay", "ffplay"):
        if shutil.which(player):
            cmd = [player]
            if player == "ffplay":
                cmd.extend(["-nodisp", "-autoexit", "-loglevel", "quiet"])
            cmd.append(str(wav_path))
            subprocess.run(cmd, check=False)
            return

    raise RuntimeError(
        "Nie znaleziono odtwarzacza audio. Zainstaluj 'sounddevice' i 'numpy' (lub aplay/paplay na Linux)."
    )


# ---------------------------------------------------------------------------
# Synteza mowy Piper TTS
# ---------------------------------------------------------------------------

def load_piper_voice(onnx_path: Path, json_path: Path):
    try:
        from piper import PiperVoice
    except ImportError as exc:
        raise RuntimeError(
            "Brak biblioteki 'piper-tts'. Zainstaluj: pip install piper-tts"
        ) from exc

    return PiperVoice.load(str(onnx_path), config_path=str(json_path))


def synthesize_chunk_to_wav(voice, text: str, wav_path: Path, length_scale: float) -> None:
    """Syntezuje pojedynczy fragment tekstu do pliku WAV (kompatybilne z różnymi wersjami piper-tts)."""
    with wave.open(str(wav_path), "wb") as wf:
        # Próba z nowszym API piper-tts (SynthesisConfig)
        try:
            from piper.config import SynthesisConfig

            syn_cfg = SynthesisConfig(length_scale=length_scale)
            voice.synthesize_wav(text, wf, syn_config=syn_cfg)
            return
        except Exception:
            pass

        # Starsze API piper-tts
        try:
            voice.synthesize(text, wf, length_scale=length_scale)
        except TypeError:
            voice.synthesize(text, wf)


def mode_render(
    voice,
    chunks: List[str],
    out_path: Path,
    length_scale: float,
    no_play: bool,
) -> None:
    """Najpierw przetwarza całą książkę do pliku WAV, a potem odtwarza."""
    total = len(chunks)
    print(f"\nTryb RENDER: przetwarzanie {total} fragmentów do '{out_path}'...")
    t0 = time.time()

    with tempfile.TemporaryDirectory(prefix="czytacz_") as tmp_dir:
        tmp_root = Path(tmp_dir)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_wf: Optional[wave.Wave_write] = None
        try:
            for idx, chunk in enumerate(chunks, start=1):
                part_wav = tmp_root / f"part_{idx:06d}.wav"
                synthesize_chunk_to_wav(voice, chunk, part_wav, length_scale)

                with wave.open(str(part_wav), "rb") as in_wf:
                    if out_wf is None:
                        out_wf = wave.open(str(out_path), "wb")
                        out_wf.setparams(in_wf.getparams())
                    out_wf.writeframes(in_wf.readframes(in_wf.getnframes()))

                pct = idx * 100.0 / total
                elapsed = time.time() - t0
                sys.stdout.write(f"\r  Postęp: {idx}/{total} ({pct:5.1f}%) | czas: {elapsed:5.1f}s")
                sys.stdout.flush()
        finally:
            if out_wf is not None:
                out_wf.close()

    print(f"\nGotowe! Zapisano audio: {out_path} ({format_size(out_path.stat().st_size)})")
    if not no_play:
        print("Odtwarzanie wygenerowanego pliku...")
        play_wav_file(out_path)


def mode_live(voice, chunks: List[str], length_scale: float) -> None:
    """Odtwarza na żywo: w tle generuje kolejny fragment podczas odtwarzania obecnego."""
    total = len(chunks)
    print(f"\nTryb LIVE: odtwarzanie na żywo ({total} fragmentów). Naciśnij Ctrl+C, aby przerwać.\n")
    audio_q: "queue.Queue[Optional[Tuple[int, str, Path]]]" = queue.Queue(maxsize=2)
    stop_event = threading.Event()
    errors: List[BaseException] = []

    with tempfile.TemporaryDirectory(prefix="czytacz_live_") as tmp_dir:
        tmp_root = Path(tmp_dir)

        def producer() -> None:
            try:
                for idx, chunk in enumerate(chunks, start=1):
                    if stop_event.is_set():
                        break
                    wav_path = tmp_root / f"live_{idx:06d}.wav"
                    synthesize_chunk_to_wav(voice, chunk, wav_path, length_scale)
                    while not stop_event.is_set():
                        try:
                            audio_q.put((idx, chunk, wav_path), timeout=0.2)
                            break
                        except queue.Full:
                            continue
            except BaseException as exc:
                errors.append(exc)
            finally:
                audio_q.put(None)

        worker = threading.Thread(target=producer, daemon=True)
        worker.start()

        try:
            while True:
                item = audio_q.get()
                if item is None:
                    break
                idx, chunk, wav_path = item
                preview = chunk if len(chunk) <= 80 else chunk[:77] + "..."
                print(f"[{idx}/{total}] {preview}")
                play_wav_file(wav_path)
                wav_path.unlink(missing_ok=True)
        except KeyboardInterrupt:
            print("\nPrzerwano przez użytkownika.")
            stop_event.set()
        finally:
            stop_event.set()
            worker.join(timeout=2.0)

        if errors:
            raise errors[0]

    print("\nZakończono czytanie.")


# ---------------------------------------------------------------------------
# Interfejs CLI
# ---------------------------------------------------------------------------

def parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="czytacz",
        description=(
            "Lokalny czytnik ebooków (PDF, EPUB, FB2, HTML, TXT, MD) z AI TTS (Piper). "
            "Działa na Windows i Linux z tymi samymi modelami ONNX."
        ),
    )
    parser.add_argument(
        "file",
        nargs="?",
        help="Ścieżka do pliku książki (.pdf, .epub, .fb2, .html, .txt, .md)",
    )
    parser.add_argument(
        "-m",
        "--model",
        default=DEFAULT_MODEL,
        help=f"Model głosu (domyślnie: {DEFAULT_MODEL}). Użyj --list-models, aby zobaczyć wszystkie.",
    )
    parser.add_argument(
        "--mode",
        choices=("live", "render"),
        default="live",
        help="Tryb działania: 'live' (na żywo, domyślnie) lub 'render' (najpierw przetwórz do WAV, potem odtwórz).",
    )
    parser.add_argument(
        "-o",
        "--out",
        help="Ścieżka wyjściowa WAV dla trybu 'render' (domyślnie: <nazwa_ksiazki>.wav).",
    )
    parser.add_argument(
        "--no-play",
        action="store_true",
        help="W trybie 'render': tylko zapisz plik WAV bez automatycznego odtwarzania.",
    )
    parser.add_argument(
        "--speed",
        type=float,
        default=1.0,
        help="Szybkość czytania (domyślnie: 1.0; >1.0 szybciej, <1.0 wolniej).",
    )
    parser.add_argument(
        "--from-page",
        type=int,
        help="Dla PDF: numer pierwszej strony do przeczytania (od 1).",
    )
    parser.add_argument(
        "--to-page",
        type=int,
        help="Dla PDF: numer ostatniej strony do przeczytania.",
    )
    parser.add_argument(
        "--models-dir",
        type=Path,
        default=default_models_dir(),
        help="Katalog na pobrane modele ONNX (domyślnie: ./models).",
    )
    parser.add_argument(
        "--list-models",
        action="store_true",
        help="Wyświetla listę dostępnych modeli PL/EN (męskich i damskich).",
    )
    parser.add_argument(
        "--download-model",
        help="Pobiera wskazany model i kończy działanie (przydatne do trybu offline).",
    )
    return parser.parse_args(argv)


def main(argv: Optional[List[str]] = None) -> int:
    args = parse_args(argv)
    models_dir: Path = args.models_dir

    if args.list_models:
        print_models_table(models_dir)
        return 0

    if args.download_model:
        key = args.download_model
        if key not in VOICE_MODELS:
            print(f"Nieznany model '{key}'. Użyj --list-models, aby sprawdzić dostępne klucze.")
            return 2
        onnx_path, _ = ensure_model_downloaded(VOICE_MODELS[key], models_dir)
        print(f"Model '{key}' gotowy: {onnx_path}")
        return 0

    if not args.file:
        print("Podaj ścieżkę do książki lub użyj --list-models / --help.")
        return 2

    if args.model not in VOICE_MODELS:
        print(f"Nieznany model '{args.model}'. Użyj --list-models, aby zobaczyć dostępne modele.")
        return 2

    if args.speed <= 0:
        print("Parametr --speed musi być większy od 0.")
        return 2

    book_path = Path(args.file).expanduser().resolve()
    model = VOICE_MODELS[args.model]
    length_scale = 1.0 / args.speed

    print(f"Książka: {book_path.name}")
    print(f"Model:   {model.key} ({model.lang}, {model.gender}) - {model.voice_name}")
    print(f"Tryb:    {args.mode} | Szybkość: {args.speed:.2f}x")

    raw_text = extract_book_text(book_path, args.from_page, args.to_page)
    cleaned = clean_text(raw_text)
    if not cleaned:
        print("Nie udało się wyodrębnić żadnego tekstu z pliku.")
        return 1

    chunks = split_into_chunks(cleaned)
    print(f"Wyodrębniono {len(cleaned)} znaków ({len(chunks)} fragmentów).")

    onnx_path, json_path = ensure_model_downloaded(model, models_dir)
    print("Ładowanie lokalnego modelu AI...")
    voice = load_piper_voice(onnx_path, json_path)

    if args.mode == "render":
        out_path = Path(args.out).expanduser().resolve() if args.out else book_path.with_suffix(".wav")
        mode_render(voice, chunks, out_path, length_scale, args.no_play)
    else:
        mode_live(voice, chunks, length_scale)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
