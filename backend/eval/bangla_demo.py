"""Bangla document-AI demo: normalization + extraction on a synthetic Bangla invoice.

    python -m eval.bangla_demo                 # text path (works offline)
    python -m eval.bangla_demo --ocr sample.png  # OCR path (needs tesseract-ocr-ben)

The text path shows the deterministic part; the OCR path measures what Tesseract
`ben` actually returns on a rendered sample (requires the binary + language pack).
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from app.extraction.llm import HeuristicProvider
from app.ingestion.bn_normalize import has_bangla, preprocess_bangla

BN_INVOICE = """চালান
চালান নং: চা-২০২৪-০০৪২
তারিখ: ১৫ মার্চ ২০২৪
সরবরাহকারী: মেসার্স রহমান ট্রেডার্স
ক্রেতা: গ্লোবেক্স করপোরেশন
উপমোট: ১,০০০.০০
ভ্যাট: ১০০.০০
মোট: ৳ ১,১০০.০০ BDT
"""
EXPECTED = {
    "invoice_number": "চা-2024-0042",
    "invoice_date": "2024-03-15",
    "supplier_name": "মেসার্স রহমান ট্রেডার্স",
    "customer_name": "গ্লোবেক্স করপোরেশন",
    "subtotal": "1000.00",
    "tax": "100.00",
    "total": "1100.00",
    "currency": "BDT",
}
FONT_CANDIDATES = (
    "/usr/share/fonts/truetype/noto/NotoSansBengali-Regular.ttf",
    "/usr/share/fonts/truetype/noto/NotoSerifBengali-Regular.ttf",
)


def extract_text(raw_text: str) -> dict:
    assert has_bangla(raw_text), "input has no Bangla characters"
    processed = preprocess_bangla("=== PAGE 1 ===\n" + raw_text)
    payload = HeuristicProvider().extract(processed)
    return {name: (payload["fields"][name] or {}).get("value") for name in EXPECTED}


def render_sample(path: Path, lines: list[str]) -> bool:
    try:
        from PIL import Image, ImageDraw, ImageFont
    except ImportError:
        return False
    font_path = next((p for p in FONT_CANDIDATES if Path(p).exists()), None)
    if font_path is None:
        return False
    font = ImageFont.truetype(font_path, 36)
    img = Image.new("RGB", (1600, 900), "white")
    draw = ImageDraw.Draw(img)
    y = 60
    for line in lines:
        draw.text((80, y), line, font=font, fill="black")
        y += 80
    path.parent.mkdir(parents=True, exist_ok=True)
    img.save(path)
    return True


def ocr_image(path: Path, langs: str = "ben+eng") -> str:
    import pytesseract
    from PIL import Image
    return pytesseract.image_to_string(Image.open(path), lang=langs)


def main() -> None:
    parser = argparse.ArgumentParser(description="Bangla invoice normalization/extraction demo")
    parser.add_argument("--ocr", default=None, help="PNG to OCR with tesseract (lang ben+eng)")
    parser.add_argument("--make-sample", default=None, help="render a Bangla sample PNG to this path")
    args = parser.parse_args()

    if args.make_sample:
        ok = render_sample(Path(args.make_sample), BN_INVOICE.splitlines())
        print(f"sample rendered: {ok} ({args.make_sample})")

    raw = BN_INVOICE
    if args.ocr:
        try:
            raw = ocr_image(Path(args.ocr))
        except Exception as e:
            print(f"OCR unavailable ({type(e).__name__}: {e}); falling back to text path.\n")
            raw = BN_INVOICE

    got = extract_text(raw)
    correct = sum(1 for k, v in EXPECTED.items() if got.get(k) == v)
    print(json.dumps({"fields": got, "exact_fields": f"{correct}/{len(EXPECTED)}",
                      "used_ocr": bool(args.ocr)}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
