"""What the OCR back-ends can really read. Only supported profiles are offered in the UI.

Sources: RapidOCR documentation (model list). The default RapidOCR recognition model handles
Chinese + English (and Latin letters/digits). Other scripts need extra recognition models that the
newer `rapidocr` (v3) package fetches on first use; Tesseract needs its own language data.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class OcrProfile:
    key: str
    label: str
    note: str
    rapid_lang: str | None          # rapidocr v3 `Rec.lang_type`, None = bundled default
    needs_download: bool
    tesseract_code: str


PROFILES = {
    "default": OcrProfile("default", "English + Chinese (bundled)",
                          "Works offline. Verified in manual testing for English, German, French, Spanish text.",
                          None, False, "eng+chi_sim"),
    "latin": OcrProfile("latin", "Latin-script languages",
                        "Needs the optional 'rapidocr' v3 package; downloads a ~10 MB model on first use. Untested here.",
                        "latin", True, "eng+deu+fra+spa+ita+por+tur"),
    "japan": OcrProfile("japan", "Japanese", "Needs 'rapidocr' v3 + model download. Untested here.", "japan", True, "jpn"),
    "korean": OcrProfile("korean", "Korean", "Needs 'rapidocr' v3 + model download. Untested here.", "korean", True, "kor"),
    "cyrillic": OcrProfile("cyrillic", "Cyrillic (Russian, Ukrainian...)",
                           "Needs 'rapidocr' v3 + model download. Untested here.", "cyrillic", True, "rus+ukr"),
    "arabic": OcrProfile("arabic", "Arabic", "Needs 'rapidocr' v3 + model download. Untested here.", "arabic", True, "ara"),
}


def available_profiles(rapidocr_v3_installed: bool) -> list[OcrProfile]:
    """Profiles that can actually work with what is installed (never advertise the impossible)."""
    return [p for p in PROFILES.values() if not p.needs_download or rapidocr_v3_installed]


def profile_or_default(key: str) -> OcrProfile:
    return PROFILES.get(key, PROFILES["default"])
