# Bangla document AI demo

Small, isolated addition showing Bangla handling without changing the core pipeline.

## What is implemented

- `backend/app/ingestion/bn_normalize.py`
  - Bengali digits `০-৯` → ASCII `0-9`
  - `৳` / `টাকা` → `BDT`
  - common invoice labels (`চালান নং`, `তারিখ`, `সরবাহারকারী`/`সরবাহকারী`, `ক্রেতা`,
    `উপমোট`, `মোট`, `ভ্যাট`, `কর`, …) → the English labels used by the extractor
  - Bangla month-name dates (`১৫ মার্চ ২০২৪`) and unambiguous `d/m/Y` → ISO `YYYY-MM-DD`
  - label replacement uses Bangla letter boundaries so `কর` does not rewrite `করপোরেশন`
- `HeuristicProvider` regexes accept Bengali letters in invoice numbers; `BDT` was added to
  known ISO codes.
- `backend/eval/bangla_demo.py` — synthetic Bangla invoice → normalization → extraction.
- Tests in `backend/tests/unit/test_bangla.py` (5 tests, run offline).

## Run it

```bash
cd backend
.venv/bin/python -m eval.bangla_demo
# OCR path (needs Tesseract + Bangla pack + Noto font):
sudo apt install tesseract-ocr-ben fonts-noto-core
.venv/bin/python -m eval.bangla_demo --make-sample /tmp/bangla_invoice.png --ocr /tmp/bangla_invoice.png
```

`eval.bangla_demo` prints extracted fields and the exact-field count. If the Tesseract
binary/language pack is missing it falls back to the text path and says so.

## Honest limits

- Tesseract `ben` accuracy on real scans/photos is not measured here; run `--ocr` on your
  hardware and record the result.
- ReportLab/CSS complex-script shaping is imperfect; use a real Bangla invoice/scan to
  test end-to-end.
- Handwriting, mixed Bengali-English layouts and Bangla numerals inside OCR noise still
  benefit from a stronger OCR model (e.g. a fine-tuned vision model) — out of scope.
