"""Builds the word lists in app/data/ from public sources (run once, when preparing a release).

Sources:
- First names: IBGE census, via github.com/datasets-br/prenomes (ODC-PDDL)
- Municipalities and states: IBGE, via github.com/kelvins/municipios-brasileiros (MIT)
- Common words: LibreOffice pt_BR Hunspell dictionary (LGPLv3/MPL), used only to flag which
  names are also everyday words (e.g. "rosa", "natal"). It is not shipped.

Usage: python build_data.py RAW_DIR OUTPUT_DIR
RAW_DIR must contain nomes.csv, municipios.csv, estados.csv, pt_BR.dic, pt_BR.aff
"""
import csv
import sys
from pathlib import Path

from spylls.hunspell import Dictionary

raw, out = Path(sys.argv[1]), Path(sys.argv[2])
hunspell = Dictionary.from_files(str(raw / "pt_BR"))
CONNECTORS = {"de", "da", "do", "das", "dos", "d'"}


def is_common_word(w: str) -> int:
    return int(hunspell.lookup(w.lower()))


rows = list(csv.DictReader(open(raw / "nomes.csv", encoding="utf-8")))
with open(out / "first_names.tsv", "w", encoding="utf-8") as f:
    f.write("# name_without_accents\tfrequency\tis_common_word\n")
    for r in rows:
        total = sum(int(v or 0) for k, v in r.items() if k != "Nome")
        if total >= 300 and len(r["Nome"]) >= 2:
            name = r["Nome"].lower()
            f.write(f"{name}\t{total}\t{is_common_word(name)}\n")

ufs = {r["codigo_uf"]: r["uf"] for r in csv.DictReader(open(raw / "estados.csv", encoding="utf-8-sig"))}
with open(out / "municipalities.tsv", "w", encoding="utf-8") as f:
    f.write("# name\tuf\tis_capital\tis_common_word\n")
    for r in csv.DictReader(open(raw / "municipios.csv", encoding="utf-8")):
        name = r["nome"]
        parts = [x for x in name.replace("-", " ").split() if x.lower() not in CONNECTORS]
        common = int(all(is_common_word(x) for x in parts))  # e.g. "Feliz Natal"
        f.write(f"{name}\t{ufs[r['codigo_uf']]}\t{r['capital']}\t{common}\n")

with open(out / "states.tsv", "w", encoding="utf-8") as f:
    f.write("# name\tuf\n")
    for r in csv.DictReader(open(raw / "estados.csv", encoding="utf-8-sig")):
        f.write(f"{r['nome']}\t{r['uf']}\n")
print("done")
