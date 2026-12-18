"""
Anonymizes a PDF and checks, in the output file, what disappeared and what stayed.

Usage, from the program folder:
    .venv/bin/python evaluation/pdf_leak_test.py                       # the bundled fixtures
    .venv/bin/python evaluation/pdf_leak_test.py FILE.pdf EXPECTED.json  # your own file

EXPECTED.json: {"must_disappear": [...], "must_remain": [...], "known_limits": {"items": [...]}}
Results are saved to evaluation/results/pdf-leak-DATE.json.
"""

from __future__ import annotations

import json
import re
import sys
import tempfile
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))


def squash(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip()


def check(pdf: Path, expected: dict, anonymizer, mode: str) -> dict:
    import pymupdf
    import pdf_anonymizer

    original = squash(" ".join(p.get_text() for p in pymupdf.open(pdf)))
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "out.pdf"
        report = pdf_anonymizer.anonymize_pdf(pdf, out, anonymizer, mode=mode)
        doc = pymupdf.open(out)
        text = squash(" ".join(p.get_text() for p in doc))
    # Text is compared without line breaks, so values split across lines are still found.
    # Only strings readable in the original file are judged (some fonts lose ligatures:
    # "geográfica" can read "geográ ca" before and after).
    readable = lambda items: [s for s in items if squash(s) in original]  # noqa: E731
    secrets = readable(expected.get("must_disappear", []))
    labels = readable(expected.get("must_remain", []))
    leaked = [s for s in secrets if squash(s) in text]
    over = [s for s in labels if squash(s) not in text]
    limits = [s for s in readable(expected.get("known_limits", {}).get("items", [])) if squash(s) in text]
    unreadable = [s for s in expected.get("must_disappear", []) if s not in secrets]
    n = len(secrets)
    return {
        "file": str(pdf), "mode": mode,
        "hidden": f"{n - len(leaked)}/{n}",
        "not_checkable_unreadable_in_original": unreadable,
        "leaked": leaked,
        "over_redacted_labels": over,
        "known_limits_still_visible": limits,
        "report": {k: v for k, v in report.items() if k != "mapping"},
    }


def main():
    from engine import Anonymizer

    args = sys.argv[1:]
    if args:
        pairs = [(Path(args[0]), Path(args[1]))]
    else:
        fx = HERE / "fixtures"
        exp = fx / "cadastro.expected.json"
        pairs = [(fx / "cadastro-lmodern.pdf", exp), (fx / "cadastro-fonte-type1.pdf", exp)]
    anonymizer = Anonymizer()
    results = []
    for pdf, exp in pairs:
        expected = json.loads(exp.read_text(encoding="utf-8"))
        for mode in ("total", "pseudo"):
            r = check(pdf, expected, anonymizer, mode)
            results.append(r)
            print(f"{pdf.name} [{mode}]: hidden {r['hidden']}, leaked {len(r['leaked'])}, "
                  f"labels lost {len(r['over_redacted_labels'])}, extractor {r['report']['extractor']}")
            for s in r["leaked"]:
                print("   leaked:", s)
            for s in r["over_redacted_labels"]:
                print("   label lost:", s)
    out = HERE / "results" / f"pdf-leak-{datetime.now():%Y%m%d-%H%M%S}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    print("\nSaved to", out)


if __name__ == "__main__":
    main()
