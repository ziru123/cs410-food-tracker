"""Offline image OCR. Apple Vision on macOS; Tesseract elsewhere if installed."""
import argparse
import json
from pathlib import Path
import platform
import shutil
import subprocess
import tempfile
import threading

ROOT = Path(__file__).resolve().parent
_BUILD_LOCK = threading.Lock()


def group_fragments(fragments):
    """Join left/right OCR fragments sharing a row; return top-to-bottom text."""
    rows = []
    for fragment in sorted(fragments, key=lambda f: (-f['y'], f['x'])):
        best = next((row for row in rows if abs(row[0]['y'] - fragment['y'])
                     <= min(row[0]['height'], fragment['height']) * 0.55), None)
        if best is None:
            rows.append([fragment])
        else:
            best.append(fragment)
    return '\n'.join(' '.join(f['text'] for f in sorted(row, key=lambda f: f['x'])) for row in rows)


def backend():
    if platform.system() == 'Darwin' and shutil.which('swiftc'):
        return 'Apple Vision (accurate, English, on-device)'
    if shutil.which('tesseract'):
        return 'Tesseract (English, page segmentation mode 6)'
    return None


def recognize(image_path):
    path = Path(image_path).resolve()
    if not path.is_file() or path.stat().st_size > 10 * 1024 * 1024:
        raise ValueError('Choose an image smaller than 10 MB')
    selected = backend()
    try:
        if selected and selected.startswith('Apple'):
            with _BUILD_LOCK:
                cache = ROOT / '.cache'
                cache.mkdir(exist_ok=True)
                executable = cache / 'receipt-ocr'
                source = ROOT / 'ocr_vision.swift'
                if not executable.exists() or executable.stat().st_mtime < source.stat().st_mtime:
                    # Atomic replacement so a second worker cannot run a half-written binary.
                    with tempfile.TemporaryDirectory(dir=cache) as folder:
                        built = Path(folder) / 'receipt-ocr'
                        subprocess.run(['swiftc', '-O', str(source), '-o', str(built)],
                                       check=True, capture_output=True, text=True, timeout=120)
                        built.replace(executable)
            result = subprocess.run([str(executable), str(path)], capture_output=True,
                                    text=True, check=True, timeout=45)
            fragments = json.loads(result.stdout)
            return {'text': group_fragments(fragments), 'engine': selected,
                    'fragments': fragments}
        if selected:
            result = subprocess.run(['tesseract', str(path), 'stdout', '-l', 'eng', '--psm', '6'],
                                    capture_output=True, text=True, check=True, timeout=45)
            return {'text': result.stdout.strip(), 'engine': selected, 'fragments': []}
        raise ValueError('Image OCR requires macOS with Swift command-line tools, or Tesseract with English data. You can still paste receipt text.')
    except subprocess.TimeoutExpired as error:
        raise ValueError('OCR timed out. Try a smaller, cropped image.') from error
    except subprocess.CalledProcessError as error:
        raise ValueError('OCR failed: ' + error.stderr.strip()[-600:]) from error


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('image', type=Path)
    args = parser.parse_args()
    try:
        print(json.dumps(recognize(args.image), indent=2))
    except (ValueError, OSError) as error:
        parser.exit(2, str(error) + '\n')
