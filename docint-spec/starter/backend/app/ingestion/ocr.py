"""OCR with image preprocessing tuned for poor-quality scans and photos.

Strategy (cheap first, expensive only when needed):
  1. grayscale -> upscale if tiny -> deskew -> OCR
  2. if mean confidence is low: denoise + adaptive threshold -> OCR again, keep the better result
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field

import cv2
import numpy as np
import pytesseract
from PIL import Image
from pytesseract import Output, TesseractNotFoundError

from app.config import Settings
from app.ingestion.errors import IngestionError
from app.ingestion.textutil import normalize_text

log = logging.getLogger(__name__)

LOW_CONFIDENCE = 60.0
OCR_TIMEOUT_S = 120
MIN_SIDE_PX = 600


@dataclass
class OcrOutcome:
    text: str
    confidence: float | None
    warnings: list[str] = field(default_factory=list)


def to_gray(img: Image.Image) -> np.ndarray:
    if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
        rgba = img.convert("RGBA")
        bg = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
        img = Image.alpha_composite(bg, rgba)
    return np.array(img.convert("L"))


def estimate_skew(gray: np.ndarray) -> float:
    """Projection-profile skew estimate in degrees (positive = rotate counter-clockwise to fix)."""
    h, w = gray.shape
    scale = 800 / max(h, w)
    small = cv2.resize(gray, (max(1, int(w * scale)), max(1, int(h * scale))),
                       interpolation=cv2.INTER_AREA) if scale < 1 else gray
    _, bw = cv2.threshold(small, 0, 255, cv2.THRESH_BINARY_INV | cv2.THRESH_OTSU)
    if cv2.countNonZero(bw) < 50:
        return 0.0
    center = (bw.shape[1] / 2, bw.shape[0] / 2)

    def score(angle: float) -> float:
        m = cv2.getRotationMatrix2D(center, angle, 1.0)
        rot = cv2.warpAffine(bw, m, (bw.shape[1], bw.shape[0]), flags=cv2.INTER_NEAREST, borderValue=0)
        return float(np.var(rot.sum(axis=1, dtype=np.float64)))

    coarse = max(np.arange(-10.0, 10.01, 1.0), key=score)
    fine = max(np.arange(coarse - 1.0, coarse + 1.01, 0.2), key=score)
    return float(fine)


def prepare(img: Image.Image) -> np.ndarray:
    """Grayscale, upscale small images, deskew."""
    gray = to_gray(img)
    h, w = gray.shape
    if max(h, w) < 1200:
        f = min(3.0, 1200 / max(h, w))
        gray = cv2.resize(gray, None, fx=f, fy=f, interpolation=cv2.INTER_CUBIC)
    angle = estimate_skew(gray)
    if abs(angle) >= 0.3:
        m = cv2.getRotationMatrix2D((gray.shape[1] / 2, gray.shape[0] / 2), angle, 1.0)
        gray = cv2.warpAffine(gray, m, (gray.shape[1], gray.shape[0]),
                              flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
    return gray


def binarize(gray: np.ndarray) -> np.ndarray:
    """Second-pass variant for noisy / unevenly lit images."""
    if gray.shape[0] * gray.shape[1] < 6_000_000:
        gray = cv2.fastNlMeansDenoising(gray, None, h=12, templateWindowSize=7, searchWindowSize=21)
    else:
        gray = cv2.medianBlur(gray, 3)
    return cv2.adaptiveThreshold(gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 35, 15)


def _run_tesseract(arr: np.ndarray, langs: str) -> dict:
    try:
        return pytesseract.image_to_data(arr, lang=langs, output_type=Output.DICT, timeout=OCR_TIMEOUT_S)
    except TesseractNotFoundError:
        raise IngestionError("OCR_UNAVAILABLE", "tesseract binary not found (install tesseract-ocr)")
    except RuntimeError as e:   # timeout or tesseract failure
        raise IngestionError("OCR_FAILED", f"tesseract error: {e}")


def _parse(data: dict) -> tuple[str, float | None, float]:
    lines: dict[tuple, list[str]] = {}
    confs: list[float] = []
    good = 0.0
    for i, raw in enumerate(data["text"]):
        word = (raw or "").strip()
        if not word:
            continue
        conf = float(data["conf"][i])
        if conf < 0:
            continue
        lines.setdefault((data["block_num"][i], data["par_num"][i], data["line_num"][i]), []).append(word)
        confs.append(conf)
        if conf >= 50:
            good += conf / 100
    out: list[str] = []
    prev_block = None
    for key, words in lines.items():
        if prev_block is not None and key[0] != prev_block:
            out.append("")
        out.append(" ".join(words))
        prev_block = key[0]
    mean = sum(confs) / len(confs) if confs else None
    return normalize_text("\n".join(out)), mean, good


def ocr_page_image(img: Image.Image, settings: Settings) -> OcrOutcome:
    warnings: list[str] = []
    if min(img.size) < MIN_SIDE_PX:
        warnings.append("LOW_RESOLUTION")

    gray = prepare(img)
    text, conf, good = _parse(_run_tesseract(gray, settings.ocr_langs))

    if conf is None or conf < LOW_CONFIDENCE:
        text2, conf2, good2 = _parse(_run_tesseract(binarize(gray), settings.ocr_langs))
        if good2 > good:
            text, conf, good = text2, conf2, good2
            warnings.append("OCR_RETRY_BINARIZED")

    if not text.strip():
        warnings.append("NO_TEXT_DETECTED")
    elif conf is not None and conf < LOW_CONFIDENCE:
        warnings.append("LOW_OCR_CONFIDENCE")
    return OcrOutcome(text=text, confidence=round(conf, 1) if conf is not None else None, warnings=warnings)
