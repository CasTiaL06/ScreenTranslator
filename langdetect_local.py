"""Small, dependency-free language filter.

Purpose: decide *locally* whether a piece of text is already in the target language (or is not
translatable at all) so it is not sent to a provider. It is deliberately conservative: when it is
not sure it says UNKNOWN and the text is sent to the provider, which makes the final call.

Limits (by design): Latin-script language identification is stop-word based and covers 13
languages; non-Latin scripts are identified by Unicode ranges only (ru/uk, ar/fa and zh/ja are
approximate). It is NOT a general language-ID model.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from enum import Enum


class Verdict(str, Enum):
    TRANSLATE = "translate"           # foreign (or at least not target) -> send
    TARGET = "target"                 # already in target language -> skip
    MIXED = "mixed"                   # some lines target, some foreign -> send, keep target parts
    NON_LINGUISTIC = "non_linguistic" # numbers, units, versions, paths, brands -> skip
    UNKNOWN = "unknown"               # not sure -> send, provider decides


@dataclass(frozen=True)
class Detection:
    lang: str | None
    confidence: float
    script: str
    reliable: bool


def _ranges(*pairs):
    return tuple(pairs)


_SCRIPTS = {
    "latin": _ranges((0x41, 0x5A), (0x61, 0x7A), (0xC0, 0x24F), (0x1E00, 0x1EFF)),
    "cyrillic": _ranges((0x400, 0x52F),),
    "greek": _ranges((0x370, 0x3FF), (0x1F00, 0x1FFF)),
    "arabic": _ranges((0x600, 0x6FF), (0x750, 0x77F), (0xFB50, 0xFDFF), (0xFE70, 0xFEFF)),
    "hebrew": _ranges((0x590, 0x5FF),),
    "devanagari": _ranges((0x900, 0x97F),),
    "thai": _ranges((0xE00, 0xE7F),),
    "hangul": _ranges((0xAC00, 0xD7AF), (0x1100, 0x11FF), (0x3130, 0x318F)),
    "kana": _ranges((0x3040, 0x30FF), (0x31F0, 0x31FF)),
    "han": _ranges((0x4E00, 0x9FFF), (0x3400, 0x4DBF)),
}

_SCRIPT_OF_LANG = {
    "ru": "cyrillic", "uk": "cyrillic", "bg": "cyrillic", "el": "greek", "ar": "arabic", "fa": "arabic",
    "he": "hebrew", "hi": "devanagari", "th": "thai", "ko": "hangul", "ja": "kana", "zh": "han",
}

# Common function words per language (lower-case).
_STOP = {
    "en": "the and of to in is that it for with as was on are be this have from or by not but you your can all will an at we they their has been more if which when what there one about would out up so do new",
    "de": "der die das und ist nicht ein eine zu den dem mit von für auf auch es sich im als aber wie oder wenn nur noch wird sind bei nach aus wir sie ich du kann haben hat werden einen einer diese dieser",
    "fr": "le la les des est une un et en du que qui dans pour pas sur au avec ce il elle vous nous ne se sont plus par mais ou comme être avoir cette ces leur son sa ses aux très aussi",
    "es": "el la los las de que y en un una es por con no para se su al lo como más pero sus le ya o este sí porque esta entre cuando muy sin sobre también me hasta hay donde quien desde todo nos",
    "it": "il lo la i gli le di che e un una è per con non si da al del della dei delle più come ma anche sono questo questa nel nella suo sua ha hanno essere molto quando tutti",
    "pt": "o a os as de que e um uma é para com não em se do da dos das mais como mas por seu sua ao na no são foi tem já também muito quando você nós ele ela isso esta este",
    "nl": "de het een en van is dat niet op te in voor met zijn er maar om ook als aan bij nog dan wordt naar uit door heeft over deze die dit zo ik je we ze kan",
    "tr": "bir bu ve için ile de da mi mı mu mü ne çok daha olarak gibi ama en ya veya değil var yok her kadar sonra önce olan oldu ben sen biz siz onlar şey kendi bunu şu o hakkında tüm bütün",
    "pl": "i w nie na z do to się jest że o jak ale po co tak za od przez czy już tylko jego jej ich dla który która które być może przy oraz też są był",
    "sv": "och i att det som en är på för med av inte den har till de om ett var jag vi du han hon kan men så eller från vid sig alla också när",
    "id": "yang dan di ini itu dengan untuk tidak dari dalam akan pada juga saya kami anda ke ada atau oleh sudah bisa lebih karena seperti telah kita mereka adalah",
    "ro": "și în de la cu nu un o este pe că care se mai din pentru sau dar ca el ea sunt fi foarte acest această când toate lor",
    "cs": "a se na je že to s v z do jako ale pro si by který být nebo jsou jeho její tak má tento tato když také již jen",
}
_STOP = {lang: frozenset(words.split()) for lang, words in _STOP.items()}

# characters that are (almost) unique to a language -> strong evidence even for a single word
_UNIQUE = {"tr": "ığşİ", "pl": "ąęłńśźż", "ro": "ășț", "de": "ß", "cs": "ěřůťňď", "hu": "őű", "es": "ñ¿¡"}
# characters that merely hint at a language
_HINT = {"tr": "çöü", "de": "äöü", "fr": "éèêàçùâîôûœ", "es": "áéíóúñ", "pt": "ãõçáéíóú", "sv": "åäö",
         "pl": "óć", "it": "àèéìòù", "ro": "âî", "cs": "áéíóúýčšž", "nl": "ëï"}

_WORD = re.compile(r"[^\W\d_]+", re.UNICODE)
_UNITS = r"(?:px|ms|s|sec|min|h|kb|mb|gb|tb|kib|mib|gib|hz|khz|mhz|ghz|fps|%|°c|°f|w|kw|v|a|ma|mah|kg|g|mg|m|km|cm|mm|rpm|dpi|db|x)"
_NUM_UNIT = re.compile(rf"^[\s\d.,:/\-+*x×]*\d[\s\d.,:/\-+*x×]*\s*{_UNITS}?\.?$", re.IGNORECASE)
_VERSION = re.compile(r"^v?\d+(?:\.\d+){1,3}(?:[-+][\w.]+)?$", re.IGNORECASE)
_HEX = re.compile(r"^(?:0x)?[0-9a-f]{6,}$", re.IGNORECASE)
_URLISH = re.compile(r"(?:https?://|www\.|[\w.+-]+@[\w-]+\.\w+|[A-Za-z]:\\|\\\\|/[\w.-]+/[\w.-]+|\.\w{2,4}$)")
_CAMEL = re.compile(r"^(?:[a-z]+[A-Z][A-Za-z0-9]*|[A-Z][a-z]+[A-Z][A-Za-z0-9]*)$")
_ALNUM_MIX = re.compile(r"^(?=.*[A-Za-z])(?=.*\d)[A-Za-z0-9\-_]{3,}$")
# Only genuinely untranslatable acronyms are skipped. v0.2.0 skipped EVERY all-caps token of 2-5 letters,
# which silently dropped game/UI labels such as PLAY, EXIT, SAVE, MENU, NEXT, OK.
_KNOWN_ACRONYMS = frozenset(
    "FPS HP MP XP GPU CPU RAM ROM USB HDMI SSD HDD FOV DLC UI HUD AI PC TV HD FHD UHD 4K VSYNC DPI LAN WAN VPN DNS IP "
    "URL API SDK FAQ ID PIN GB MB KB TB RGB LED LCD OLED NPC PVP PVE RPG MMO MOBA CS GG AFK DPS HDR SSAO FSR DLSS "
    "TCP UDP PING MS NAT SMS PDF ZIP EXE DLL ISO MP3 MP4 JPG PNG GIF".split())


def normalize_code(code: str) -> str:
    c = (code or "").lower().replace("_", "-")
    c = c.split("-")[0]
    return {"iw": "he"}.get(c, c)


def _script_counts(text: str) -> dict[str, int]:
    counts: dict[str, int] = {}
    for ch in text:
        o = ord(ch)
        for name, rs in _SCRIPTS.items():
            if any(lo <= o <= hi for lo, hi in rs):
                counts[name] = counts.get(name, 0) + 1
                break
    return counts


def letter_count(text: str) -> int:
    return sum(1 for ch in text if ch.isalpha())


def looks_technical(text: str) -> bool:
    """Numbers/units, versions, hex ids, URLs/paths/e-mails, product codes, camelCase brands, short acronyms."""
    t = text.strip()
    if not t:
        return True
    if not any(ch.isalpha() for ch in t):
        return True
    if "\n" in t or " " in t:
        return bool(_NUM_UNIT.match(t)) or bool(_URLISH.search(t))
    return bool(_NUM_UNIT.match(t) or _VERSION.match(t) or _HEX.match(t) or _URLISH.search(t)
                or _CAMEL.match(t) or _ALNUM_MIX.match(t) or t in _KNOWN_ACRONYMS)


def detect(text: str) -> Detection:
    counts = _script_counts(text)
    total = sum(counts.values())
    if total == 0:
        return Detection(None, 0.0, "none", False)
    script = max(counts, key=counts.get)

    if counts.get("kana", 0) > 0 and counts.get("kana", 0) + counts.get("han", 0) >= 0.6 * total:
        return Detection("ja", 0.9, "kana", True)
    if script == "hangul":
        return Detection("ko", 0.95, script, True)
    if script == "han":
        return Detection("zh", 0.6, script, False)       # could also be Japanese kanji without kana
    if script == "cyrillic":
        uk = sum(text.count(c) for c in "їєіґЇЄІҐ")
        return Detection("uk" if uk else "ru", 0.7, script, False)
    if script == "arabic":
        fa = sum(text.count(c) for c in "پچژگ")
        return Detection("fa" if fa else "ar", 0.7, script, False)
    if script == "greek":
        return Detection("el", 0.95, script, True)
    if script == "hebrew":
        return Detection("he", 0.95, script, True)
    if script == "devanagari":
        return Detection("hi", 0.8, script, True)
    if script == "thai":
        return Detection("th", 0.95, script, True)

    # ---- Latin script ----------------------------------------------------------------
    words = _WORD.findall(text.lower())
    n = len(words)
    if n == 0:
        return Detection(None, 0.0, "latin", False)
    hits = {lang: sum(1 for w in words if w in sw) for lang, sw in _STOP.items()}
    uniq = {lang: sum(text.count(c) for c in chars) for lang, chars in _UNIQUE.items()}
    hint = {lang: sum(text.lower().count(c) for c in chars) for lang, chars in _HINT.items()}

    score = {}
    for lang in _STOP:
        score[lang] = hits[lang] + 1.5 * min(uniq.get(lang, 0), 3) + 0.4 * min(hint.get(lang, 0), 4)
    for lang in _UNIQUE:
        score.setdefault(lang, 1.5 * min(uniq[lang], 3))

    ranked = sorted(score.items(), key=lambda kv: kv[1], reverse=True)
    (best, best_s), (_, second_s) = ranked[0], ranked[1]
    if best_s <= 0:
        return Detection(None, 0.0, "latin", False)

    margin = (best_s - second_s) / best_s
    strong_chars = uniq.get(best, 0) >= 1 and best in _UNIQUE
    reliable = (n >= 3 and hits[best] >= 2 and margin >= 0.3) or (strong_chars and margin >= 0.3) \
        or (n >= 6 and hits[best] >= 3 and margin >= 0.2)
    conf = min(1.0, 0.3 * min(n, 6) / 6 + 0.45 * margin + 0.25 * min(hits[best] / max(n, 1) * 2, 1))
    return Detection(best, round(conf, 3), "latin", reliable)


def classify(text: str, target_code: str) -> Verdict:
    """Decide what to do with one OCR block for the given target language."""
    t = text.strip()
    if looks_technical(t):
        return Verdict.NON_LINGUISTIC
    target = normalize_code(target_code)

    lines = [ln.strip() for ln in t.split("\n") if ln.strip() and letter_count(ln) > 0]
    if not lines:
        return Verdict.NON_LINGUISTIC
    # evaluate whole text first (more words -> better evidence), then per line for mixing
    whole = detect(t)
    states = []
    for ln in lines:
        d = detect(ln) if len(lines) > 1 else whole
        if looks_technical(ln):
            states.append("skip")
        elif d.lang == target and d.reliable:
            states.append("target")
        elif d.script not in ("none",) and _SCRIPT_OF_LANG.get(target, "latin") != d.script and d.script != "han":
            states.append("foreign")          # a different writing system than the target's: certainly foreign
        elif d.lang is not None and d.lang != target and d.reliable:
            states.append("foreign")
        else:
            states.append("unknown")

    if all(s in ("target", "skip") for s in states) and "target" in states:
        return Verdict.TARGET
    if "target" in states and any(s in ("foreign", "unknown") for s in states):
        return Verdict.MIXED
    if "foreign" in states:
        return Verdict.TRANSLATE
    if all(s == "skip" for s in states):
        return Verdict.NON_LINGUISTIC
    return Verdict.UNKNOWN


# ---------------------------------------------------------------------------------------------------
# Translation quality checks (used to catch untranslated / half-translated / truncated results)
# ---------------------------------------------------------------------------------------------------
_LONG_LETTER_RUN = re.compile(r"[^\W\d_]{18,}", re.UNICODE)


def has_spaceless_token(text: str) -> bool:
    """OCR sometimes drops the spaces of small text ('Allrequiredfileshave...'). A letter run this long is
    almost never a real word (the exception, long compounds, is harmless: the provider just returns the text)."""
    return bool(_LONG_LETTER_RUN.search(text))


def foreign_ratio(text: str, target_code: str, window: int = 6) -> float:
    """Fraction of 6-word windows that are reliably in another language than the target."""
    words = text.split()
    if len(words) < 4:
        return 0.0
    starts = list(range(0, max(1, len(words) - window + 1), 3))
    if starts[-1] + window < len(words):
        starts.append(len(words) - window)
    bad = total = 0
    for i in starts:
        win = " ".join(words[i:i + window])
        if len([w for w in win.split() if any(c.isalpha() for c in w)]) < 4:
            continue
        total += 1
        if classify(win, target_code) is Verdict.TRANSLATE:
            bad += 1
    return bad / total if total else 0.0


def suspect_translation(src: str, translated: str, target_code: str, needs_translation: bool = True) -> str | None:
    """Return why a provider result looks wrong ('empty', 'unchanged', 'too_short', 'still_foreign') or None.

    'unchanged' is only raised for text that is not obviously untranslatable (numbers, paths, acronyms...)."""
    norm = lambda t: " ".join(t.lower().split())
    if not translated.strip():
        return "empty"
    unchanged = norm(translated) == norm(src)
    if unchanged or not needs_translation:
        if looks_technical(src):
            return None
        verdict = classify(src, target_code)
        if verdict in (Verdict.TARGET, Verdict.NON_LINGUISTIC):
            return None
        return "unchanged"
    if len(src) >= 80 and len(translated) < 0.3 * len(src):
        return "too_short"
    if len(translated.split()) >= 8 and foreign_ratio(translated, target_code) >= 0.2 and \
            classify(src, target_code) is not Verdict.MIXED:
        return "still_foreign"
    return None
