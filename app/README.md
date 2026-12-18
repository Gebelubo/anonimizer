# Anonymizer — developer notes

Local desktop tool that removes personal data from Portuguese text and PDFs.
User-facing documentation (Portuguese) is in `../LEIA-ME.txt`.

## Layout

| File | Role |
|---|---|
| `app.py` | Desktop window (pywebview) and JS bridge; browser fallback on 127.0.0.1 |
| `engine.py` | `DetectionEngine` (runs detectors), `Anonymizer` (replacement via Presidio Anonymizer), `Pseudonyms` |
| `detection.py` | Detectors (`context`, `gazetteer`, `spacy`, `spacy_truecase`, optional `transformers`, `gliner`) and `combine()` |
| `br_documents.py` | Brazilian documents: regex to find, `brutils` check digits to confirm, keywords to disambiguate |
| `structured.py` | `fields` ("Label: value" lines), `secrets` (detect-secrets formats, entropy, MAC, VIN, coordinates, ICD-10, CRM/OAB, internal IDs) and `label_zones()` |
| `slm.py` | Optional Ollama detector: JSON-schema output, verbatim-only matches, per-paragraph cache |
| `pdf_anonymizer.py` | PDF pipeline: docling-parse words → detection → PyMuPDF redaction; Docling OCR only for scanned pages |
| `install_extras.py` | Installs optional OCR / BERT / GLiNER and downloads their models once |
| `data/` | IBGE first names, municipalities, states (built by `../tools/build_data.py`) |
| `evaluation/` | `tests.py` (unittest), `evaluate.py` (all detector combinations → JSON), `pdf_leak_test.py`, `fake_ollama.py`, cases and fixtures |
| `ui/` | HTML/CSS/JS interface |

## Detection

Each detector returns `Entity(start, end, entity_type, score, source)`. `combine()` groups
overlapping spans, votes on the type (source weight × score), takes the union of the spans of
the winning type and trims words that are not data. Union is deliberate: leaking is worse than
over-masking.

Internal types are English (`PERSON`, `LOCATION`, `CPF`…); `engine.DISPLAY_LABELS` maps them to
the Portuguese labels written in the output (`PESSOA`, `LOCAL`…).

After voting, `combine()` drops spans that are not data about a person (`_not_personal`):
`NEVER_ENTITY` (greetings, sentence-opening verbs, holidays), `PUBLIC_ENTITIES` (document names,
public bodies, parties, big clubs; names that are also people or places are left out on
purpose) and a single stopword that opens a sentence unless `patterns`/`fields`/`context` back
it. `_extend_people` then grows PERSON spans over an unknown first name before a known surname
and over surname particles ("dos Santos").

`br_documents.py` accepts some numbers whose check digit fails when the format is unambiguous
(PIS `123.4567.890-1`, cards grouped 4-4-4-4 / 4-6-5, `(DD) NNNN-NNNN` phones): a mistyped
document is still personal data. `ContextDetector` adds `TITLE_PERSON_CUES` (title or greeting +
capitalized word), `NEIGHBORHOOD_AFTER` (neighborhood after a street address), `UF_ALONE`
(state abbreviation after a preposition or comma) and `CENTRO`.

`Anonymizer.process` builds a replacement on demand when Presidio merges two neighbouring
entities of the same type and hands over a text that was never detected as one span (this used
to raise `KeyError`).

## Benchmark

`../test/run_benchmarks.py` scores the engine on annotated PII datasets by aligning the
anonymized text with the original and comparing where each placeholder landed with the gold
`start`/`end`. Main metric: share of rows where every in-scope gold entity was hidden. Only
categories the engine claims count (dataset `label_map` ∩ `EngineAnonymizer.supported_categories()`).
See the Portuguese README for usage and current numbers. Tune rules on `--limit 2500` and check
`--offset 2500`, and re-run `evaluation/evaluate.py` on the `cases_*.jsonl` sets: both must not
get worse.

## PDF cost model

* Text pages: docling-parse with word cells only (no AI models), one page in memory at a time.
  If its output looks garbled (fonts without a Unicode map), the page is read with PyMuPDF.
* Lines of a wrapped paragraph are joined (names split across lines), hyphenated words are
  rejoined, touching cells are glued. After redaction a cheap second pass re-reads the page
  with PyMuPDF and redacts leftovers and fragments glued to a box.
* The Presidio recognizers get a tokenizer-only spaCy pipeline; the statistical model runs once
  per page for NER (twice only on sentences changed by truecasing). `pdf.fast_mode` skips it.
* Scanned pages: Docling `StandardPdfPipeline` with OCR, `page_range` limited to those pages,
  `do_table_structure=False`, CPU threads from `pdf.ocr_threads`. Imported lazily.
* Measured on 2 CPU cores: ~0.1 s per text page (~0.05 s in fast mode).

## Status of optional parts

`transformers`, `gliner`, the Docling OCR path and a real Ollama model are written against the current APIs
(transformers `pipeline`, `GLiNER.predict_entities`, Docling 2.159 `PdfPipelineOptions` /
`convert(page_range=…)` / `Page.parsed_page.textline_cells`) but were not run end to end while
developing, because their models are hosted on Hugging Face, which was not reachable from the
build environment. The Ollama client is tested against `evaluation/fake_ollama.py`. The evaluation
script reports optional detectors as unavailable when they fail to load.
