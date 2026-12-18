"""
Evaluates every detector alone and every combination of detectors, and saves it all as JSON.

Usage (from the program folder):
    .venv/bin/python evaluation/evaluate.py                       # Linux/Mac
    .venv\\Scripts\\python evaluation\\evaluate.py                  # Windows

Options:
    --cases FILE.jsonl     test cases (default: evaluation/cases_dev.jsonl)
    --output FILE.json     where to save (default: evaluation/results/evaluation-DATE.json)
    --transformers         include the BERT NER detector (pip install transformers torch)
    --gliner               include the GLiNER detector (pip install gliner)
    --max-combo N          largest combination size to evaluate (default: all)

Metrics (0 to 1):
    coverage        share of sensitive characters that were hidden (1 - leakage)
    precision       share of hidden characters that were really sensitive
    f1              harmonic mean of coverage and precision
    protected       share of entities with at least 80% of their text hidden
    correct_type    share of entities protected and with the right type (PERSON, LOCATION…)
    false_positives spans hidden that contained no personal data (e.g. "rosa" in "camisa rosa")
"""

from __future__ import annotations

import argparse
import itertools
import json
import platform
import re
import sys
import time
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

FAMILY = {"ADDRESS": "LOCATION"}
PROTECTED_THRESHOLD = 0.8


def family(t):
    return FAMILY.get(t, t)


# --------------------------------------------------------------------------- #
def load_cases(path: Path):
    cases = []
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        c = json.loads(line)
        c.setdefault("id", n)
        c.setdefault("category", "general")
        c.setdefault("ignore", [])
        text = c["text"]
        found = []
        for e in c["entities"]:
            hit = False
            for m in re.finditer(r"(?<!\w)" + re.escape(e["text"]) + r"(?!\w)", text):
                found.append((m.start(), m.end(), e["type"], e["text"]))
                hit = True
            if not hit:
                raise ValueError(f"Case {c['id']}: '{e['text']}' does not appear in the text")
        # drop occurrences inside a longer entity ("Paulo" inside "Paulo Afonso")
        found = [o for o in found if not any(
            p is not o and p[0] <= o[0] and o[1] <= p[1] and (p[1] - p[0]) > (o[1] - o[0]) for p in found)]
        c["_gold"] = sorted(set(found))
        ignore = set()
        for t in c["ignore"]:
            for m in re.finditer(re.escape(t), text):
                ignore.update(range(m.start(), m.end()))
        c["_ignore"] = ignore
        cases.append(c)
    return cases


def score(cases, predictions):
    """predictions: one list of Entity per case, in the same order."""
    gold_total = pred_total = hit_total = 0
    n_ent = n_prot = n_type = n_fp = 0
    by_type: dict[str, list[int]] = {}
    by_cat: dict[str, list[int]] = {}
    details = []
    for c, preds in zip(cases, predictions):
        text = c["text"]
        gold_chars = set()
        for s, e, _, _ in c["_gold"]:
            gold_chars.update(i for i in range(s, e) if not text[i].isspace())
        type_at = {}
        pred_chars = set()
        for p in preds:
            for i in range(p.start, p.end):
                if not text[i].isspace():
                    pred_chars.add(i)
                    type_at[i] = p.entity_type
        hit = gold_chars & pred_chars
        gold_total += len(gold_chars)
        hit_total += len(hit)
        pred_total += len(pred_chars - c["_ignore"])

        leaked, wrong_type, fps = [], [], []
        for s, e, etype, t in c["_gold"]:
            chars = [i for i in range(s, e) if not text[i].isspace()]
            cov = sum(1 for i in chars if i in pred_chars) / max(1, len(chars))
            protected = cov >= PROTECTED_THRESHOLD
            types = [type_at[i] for i in chars if i in type_at]
            predicted = max(set(types), key=types.count) if types else None
            right = protected and predicted is not None and family(predicted) == family(etype)
            n_ent += 1
            n_prot += protected
            n_type += right
            by_type.setdefault(etype, [0, 0, 0])
            by_type[etype][0] += 1
            by_type[etype][1] += protected
            by_type[etype][2] += right
            by_cat.setdefault(c["category"], [0, 0, 0])
            by_cat[c["category"]][0] += 1
            by_cat[c["category"]][1] += protected
            if not protected:
                leaked.append({"text": t, "type": etype, "coverage": round(cov, 2)})
            elif not right:
                wrong_type.append({"text": t, "expected": etype, "detected": predicted})
        for p in preds:
            chars = {i for i in range(p.start, p.end) if not text[i].isspace()}
            if not chars or chars <= c["_ignore"]:
                continue
            if len(chars & gold_chars) / len(chars) < 0.5:
                n_fp += 1
                fps.append({"text": text[p.start:p.end], "type": p.entity_type, "source": p.source})
                by_cat.setdefault(c["category"], [0, 0, 0])
                by_cat[c["category"]][2] += 1
        details.append({
            "id": c["id"], "category": c["category"], "text": text,
            "detected": [{"text": text[p.start:p.end], "type": p.entity_type, "source": p.source} for p in preds],
            "leaked": leaked, "wrong_type": wrong_type, "false_positives": fps,
        })

    cov = hit_total / max(1, gold_total)
    prec = hit_total / max(1, pred_total)
    f1 = 2 * cov * prec / max(1e-9, cov + prec)
    r = lambda x: round(x, 4)  # noqa: E731
    return {
        "f1": r(f1), "coverage": r(cov), "precision": r(prec),
        "protected": r(n_prot / max(1, n_ent)), "correct_type": r(n_type / max(1, n_ent)),
        "false_positives": n_fp, "entities": n_ent,
        "by_type": {t: {"total": v[0], "protected": r(v[1] / v[0]), "correct_type": r(v[2] / v[0])}
                    for t, v in sorted(by_type.items())},
        "by_category": {k: {"entities": v[0], "protected": r(v[1] / v[0]) if v[0] else None, "false_positives": v[2]}
                        for k, v in sorted(by_cat.items())},
    }, details


# --------------------------------------------------------------------------- #
def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--cases", default=str(HERE / "cases_dev.jsonl"))
    ap.add_argument("--output")
    ap.add_argument("--transformers", action="store_true")
    ap.add_argument("--gliner", action="store_true")
    ap.add_argument("--max-combo", type=int, default=0)
    args = ap.parse_args()

    import detection as D
    import engine

    cases = load_cases(Path(args.cases))
    print(f"{len(cases)} cases, {sum(len(c['_gold']) for c in cases)} entities")
    print("Loading models…")
    t = time.perf_counter()
    det = engine.DetectionEngine(optional={"transformers": args.transformers, "gliner": args.gliner})
    load_s = time.perf_counter() - t
    for name, err in det.optional_errors.items():
        print(f"{name} unavailable: {err}")

    sources = list(det.detectors)
    print("Detectors:", ", ".join(sources))

    # run each detector once per case
    cache, timings = [], {s: 0.0 for s in sources}
    for c in cases:
        by_source, t_each = det.detect_each(c["text"], sources)
        cache.append(by_source)
        for k, v in t_each.items():
            timings[k] += v

    results, kept_details = [], {}
    max_k = args.max_combo or len(sources)
    for k in range(1, max_k + 1):
        for combo in itertools.combinations(sources, k):
            preds = [det.combine({s: by[s] for s in combo}, c["text"]) for c, by in zip(cases, cache)]
            metrics, details = score(cases, preds)
            name = "+".join(combo)
            results.append({"combination": name, "detectors": list(combo), **metrics})
            kept_details[name] = details
    results.sort(key=lambda r: (-r["f1"], -r["protected"], r["false_positives"]))

    singles = [r for r in results if len(r["detectors"]) == 1]
    app_combo = "+".join(s for s in sources if s in det.sources)
    previous = "+".join(s for s in sources if s in ("patterns", "spacy"))
    best = results[0]["combination"]
    everything = "+".join(sources) if len(sources) <= max_k else None

    def find(name):
        return next((r for r in results if r["combination"] == name), None)

    report = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "environment": {"python": platform.python_version(), "system": platform.platform(),
                        "spacy_model": det.spacy_model, "model_load_seconds": round(load_s, 1),
                        "optional_detectors_errors": det.optional_errors},
        "cases": {"file": str(args.cases), "count": len(cases),
                  "entities": sum(len(c["_gold"]) for c in cases)},
        "metrics_explained": {
            "coverage": "share of sensitive characters that were hidden (1 - leakage)",
            "precision": "share of hidden characters that were really sensitive",
            "f1": "harmonic mean of coverage and precision",
            "protected": f"share of entities with at least {int(PROTECTED_THRESHOLD*100)}% of their text hidden",
            "correct_type": "share of entities protected and with the right type",
            "false_positives": "hidden spans that contained no personal data",
        },
        "mean_ms_per_text": {k: round(v / len(cases) * 1000, 1) for k, v in timings.items()},
        "highlights": {
            "best_combination": find(best),
            "app_combination": find(app_combo),
            "previous_version_spacy_plus_patterns": find(previous),
            "all_detectors": find(everything) if everything else None,
        },
        "single_detectors": singles,
        "all_combinations": results,
        "details_per_case": {
            name: kept_details[name]
            for name in dict.fromkeys([r["combination"] for r in singles] + [previous, app_combo, best, everything])
            if name and name in kept_details
        },
    }

    out = Path(args.output) if args.output else HERE / "results" / f"evaluation-{datetime.now():%Y%m%d-%H%M%S}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    def row(r, mark=""):
        return (f"{r['combination'][:62]:<62} {r['f1']:.3f}  {r['coverage']:.3f}  {r['precision']:.3f}"
                f"  {r['protected']:.3f}  {r['correct_type']:.3f}  {r['false_positives']:>4} {mark}")

    head = f"{'combination':<62} {'F1':>5}  {'cover':>5}  {'prec':>5}  {'prot':>5}  {'type':>5}  {'FP':>4}"
    print("\nSingle detectors\n" + head)
    for r in singles:
        print(row(r))
    print("\nBest combinations\n" + head)
    for r in results[:10]:
        print(row(r, "<- app" if r["combination"] == app_combo else ""))
    print("\nReference\n" + head)
    if find(previous):
        print(row(find(previous), "<- previous version (spaCy + patterns)"))
    if find(app_combo):
        print(row(find(app_combo), "<- used by the app"))
    print("\nMean time per text (ms):", report["mean_ms_per_text"])
    print(f"\nFull results saved to: {out}")


if __name__ == "__main__":
    main()
