"""
Installs optional components into the program's own environment and downloads their models
once, so they work offline afterwards.

Usage, from the program folder:
    .venv/bin/python install_extras.py ocr            # Docling OCR for scanned PDFs
    .venv/bin/python install_extras.py transformers   # BERT NER for Portuguese
    .venv/bin/python install_extras.py gliner         # GLiNER PII model
    (Windows: .venv\\Scripts\\python install_extras.py ocr)

Add --enable to also switch the detector on in config.json (transformers / gliner).
The OCR is used automatically when installed; nothing to enable.

PyTorch is installed in its CPU-only build: the default Linux build pulls several GB of
GPU libraries that this program never uses.
"""

from __future__ import annotations

import json
import platform
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
CONFIG = HERE / "config.json"
CPU_TORCH_INDEX = "https://download.pytorch.org/whl/cpu"


def pip(*args):
    print("+ pip", " ".join(args))
    subprocess.check_call([sys.executable, "-m", "pip", "install", "--disable-pip-version-check", *args])


def install_cpu_torch():
    if platform.system() == "Darwin":  # macOS wheels are CPU/Metal already
        pip("torch", "torchvision")
    else:
        pip("torch", "torchvision", "--index-url", CPU_TORCH_INDEX)


def enable(key: str, value=True):
    cfg = json.loads(CONFIG.read_text(encoding="utf-8")) if CONFIG.exists() else {}
    cfg[key] = value
    CONFIG.write_text(json.dumps(cfg, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"config.json: {key} = {value}")


def setup_ocr():
    install_cpu_torch()
    pip("docling[rapidocr]")
    from docling.utils.model_downloader import download_models

    # only what the OCR path uses: page layout + RapidOCR (no tables, formulas, pictures)
    download_models(progress=True, with_layout=True, with_tableformer=False,
                    with_form_field_classifier=False, with_code_formula=False,
                    with_picture_classifier=False, with_rapidocr=True, with_easyocr=False)


def setup_transformers(turn_on: bool):
    install_cpu_torch()
    pip("transformers")
    sys.path.insert(0, str(HERE))
    import detection

    detection.TransformersDetector()  # downloads the model once
    if turn_on:
        enable("use_transformers")


def setup_gliner(turn_on: bool):
    install_cpu_torch()
    pip("gliner")
    sys.path.insert(0, str(HERE))
    import detection

    detection.GlinerDetector()  # downloads the model once
    if turn_on:
        enable("use_gliner")


def main():
    args = sys.argv[1:]
    if not args or args[0] not in ("ocr", "transformers", "gliner"):
        print(__doc__)
        sys.exit(1)
    turn_on = "--enable" in args
    {"ocr": lambda: setup_ocr(), "transformers": lambda: setup_transformers(turn_on),
     "gliner": lambda: setup_gliner(turn_on)}[args[0]]()
    print("\nPronto. A partir de agora funciona sem internet.")


if __name__ == "__main__":
    main()
