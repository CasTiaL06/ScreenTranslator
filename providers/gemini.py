"""Gemini REST client + provider: live model list (paginated, cached), structured output, validation."""
from __future__ import annotations

import hashlib
import json
import re
import time
from dataclasses import dataclass

import requests

import paths
from errors import ErrorKind, TranslationError
from providers.base import Provider, RequestItem, TranslatedItem, map_http_error
from providers.prompt import PROMPT_VERSION, RESPONSE_SCHEMA, strip_label, system_instruction, user_payload
from retry import CancelToken

BASE_URL = "https://generativelanguage.googleapis.com/v1beta"
MODEL_LIST_TTL = 12 * 3600
_EXCLUDE = re.compile(r"(embed|imagen|image|veo|tts|audio|live|robotics|computer-use|aqa|vision-only|"
                      r"gemma-3n|transcribe)", re.IGNORECASE)


@dataclass(frozen=True)
class ModelInfo:
    id: str                       # without the "models/" prefix
    display_name: str
    methods: tuple


def filter_text_models(raw_models: list[dict]) -> list[ModelInfo]:
    """Keep only models that support generateContent and look like text models."""
    out = []
    for m in raw_models:
        name = str(m.get("name", ""))
        methods = tuple(m.get("supportedGenerationMethods", []) or [])
        if "generateContent" not in methods:
            continue
        mid = name.split("/", 1)[-1]
        if not mid or _EXCLUDE.search(mid):
            continue
        out.append(ModelInfo(mid, str(m.get("displayName", mid)), methods))
    return sorted(out, key=lambda mi: mi.id)


_VER = re.compile(r"gemini-(\d+(?:\.\d+)?)-")


def pick_default_model(models: list[ModelInfo]) -> str:
    """Prefer the newest stable flash-lite, then flash, then any Gemini model. Never hard-coded."""
    def key(mi: ModelInfo):
        m = _VER.search(mi.id)
        ver = float(m.group(1)) if m else 0.0
        stable = not re.search(r"(preview|exp|experimental|\d{3}$|\d{2}-\d{2})", mi.id)
        return (ver, stable, mi.id)

    for needle in ("flash-lite", "flash"):
        fam = [m for m in models if needle in m.id and m.id.startswith("gemini")]
        if needle == "flash":
            fam = [m for m in fam if "flash-lite" not in m.id]
        if fam:
            return max(fam, key=key).id
    gem = [m for m in models if m.id.startswith("gemini")]
    return max(gem, key=key).id if gem else (models[0].id if models else "")


class GeminiClient:
    def __init__(self, api_key: str, session: requests.Session | None = None,
                 timeout: tuple = (5, 40), clock=time.time, use_disk_cache: bool = True) -> None:
        self.api_key = api_key
        self.session = session or requests.Session()
        self.timeout = timeout
        self._clock = clock
        self._mem: tuple[float, list[ModelInfo]] | None = None
        self._disk = use_disk_cache

    # -- HTTP --------------------------------------------------------------------------------
    def _request(self, method: str, url: str, timeout=None, **kwargs) -> dict:
        headers = {"x-goog-api-key": self.api_key, "Content-Type": "application/json"}
        try:
            r = self.session.request(method, url, headers=headers, timeout=timeout or self.timeout, **kwargs)
        except requests.exceptions.Timeout as exc:
            raise TranslationError(ErrorKind.TIMEOUT, exc.__class__.__name__, provider="gemini") from exc
        except requests.exceptions.ConnectionError as exc:
            raise TranslationError(ErrorKind.OFFLINE, exc.__class__.__name__, provider="gemini") from exc
        except requests.exceptions.RequestException as exc:
            raise TranslationError(ErrorKind.UNAVAILABLE, exc.__class__.__name__, provider="gemini") from exc
        if r.status_code != 200:
            raise map_http_error(r.status_code, r.text, r.headers.get("Retry-After"), "gemini")
        try:
            return r.json()
        except ValueError as exc:
            raise TranslationError(ErrorKind.INVALID_RESPONSE, "response is not JSON", provider="gemini") from exc

    # -- models ------------------------------------------------------------------------------
    def _key_id(self) -> str:
        return hashlib.sha256(self.api_key.encode()).hexdigest()[:12]

    def list_models(self, force: bool = False) -> list[ModelInfo]:
        now = self._clock()
        if not force and self._mem and now - self._mem[0] < MODEL_LIST_TTL:
            return self._mem[1]
        if not force and self._disk:
            cached = self._read_disk(now)
            if cached is not None:
                self._mem = (now, cached)
                return cached

        raw: list[dict] = []
        token = ""
        for _ in range(20):                                   # hard page cap
            params = {"pageSize": 1000}
            if token:
                params["pageToken"] = token
            data = self._request("GET", f"{BASE_URL}/models", params=params)
            raw += data.get("models", []) or []
            token = data.get("nextPageToken", "") or ""
            if not token:
                break
        models = filter_text_models(raw)
        self._mem = (now, models)
        if self._disk:
            self._write_disk(now, models)
        return models

    def _read_disk(self, now: float) -> list[ModelInfo] | None:
        try:
            d = json.loads(paths.models_cache_file().read_text("utf-8"))
            if d.get("key_id") != self._key_id() or now - float(d.get("fetched_at", 0)) > MODEL_LIST_TTL:
                return None
            return [ModelInfo(m["id"], m.get("name", m["id"]), tuple(m.get("methods", ()))) for m in d["models"]]
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def _write_disk(self, now: float, models: list[ModelInfo]) -> None:
        try:
            p = paths.models_cache_file()
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(json.dumps({"key_id": self._key_id(), "fetched_at": now,
                                     "models": [{"id": m.id, "name": m.display_name, "methods": list(m.methods)}
                                                for m in models]}), "utf-8")
        except OSError:
            pass

    def get_model(self, model_id: str) -> dict:
        return self._request("GET", f"{BASE_URL}/models/{model_id.split('/')[-1]}")

    def generate(self, model_id: str, body: dict, timeout=None) -> dict:
        return self._request("POST", f"{BASE_URL}/models/{model_id.split('/')[-1]}:generateContent", timeout=timeout, json=body)

    # -- diagnostics for the "Test API Connection" button --------------------------------------
    def test_connection(self, model_id: str = "") -> list[tuple[str, bool, str]]:
        steps: list[tuple[str, bool, str]] = []
        try:
            models = self.list_models(force=True)
            steps.append(("API key", True, f"valid, {len(models)} text models available"))
        except TranslationError as exc:
            steps.append(("API key", False, exc.user_message))
            return steps
        chosen = model_id or pick_default_model(models)
        if not any(m.id == chosen for m in models):
            steps.append(("Model", False, f"'{chosen}' is not in your model list"))
            return steps
        steps.append(("Model", True, f"{chosen} is listed and supports generateContent"))
        try:
            prov = GeminiProvider(self, chosen)
            res = prov.translate_batch([RequestItem("T1", "Hello", "label")], "Turkish", "tr", CancelToken())
            steps.append(("Test translation", True, f"'Hello' -> '{res[0].translation}'"))
        except TranslationError as exc:
            steps.append(("Test translation", False, exc.user_message))
        return steps


def extract_text(data: dict) -> str:
    fb = data.get("promptFeedback") or {}
    if fb.get("blockReason"):
        raise TranslationError(ErrorKind.BAD_REQUEST, f"blocked: {fb.get('blockReason')}", provider="gemini")
    cands = data.get("candidates") or []
    if not cands:
        raise TranslationError(ErrorKind.EMPTY_RESPONSE, "no candidates", provider="gemini")
    finish = str(cands[0].get("finishReason", ""))
    if finish == "MAX_TOKENS":                   # the JSON is cut off: the caller splits the request instead of retrying it
        raise TranslationError(ErrorKind.TRUNCATED, "finishReason=MAX_TOKENS", provider="gemini")
    parts = (cands[0].get("content") or {}).get("parts") or []
    text = "".join(str(p.get("text", "")) for p in parts if isinstance(p, dict) and not p.get("thought"))
    if not text.strip():
        raise TranslationError(ErrorKind.EMPTY_RESPONSE, f"finish={finish}", provider="gemini")
    return text


def usage_of(data: dict) -> dict:
    """Token counts only (no content): prompt / output / thinking tokens, for the Diagnostics page."""
    u = data.get("usageMetadata") or {}
    return {"prompt": int(u.get("promptTokenCount", 0) or 0), "output": int(u.get("candidatesTokenCount", 0) or 0),
            "thoughts": int(u.get("thoughtsTokenCount", 0) or 0)}


def parse_json_text(text: str):
    t = text.strip()
    if t.startswith("```"):
        t = re.sub(r"^```(?:json)?\s*|\s*```$", "", t, flags=re.IGNORECASE)
    try:
        return json.loads(t)
    except ValueError as exc:
        raise TranslationError(ErrorKind.INVALID_RESPONSE, "not valid JSON", provider="gemini") from exc


def validate_partial(parsed, items: list[RequestItem], target_name: str = "") -> tuple[list[TranslatedItem], list[str]]:
    """Validate a response; returns (valid results in request order, ids the model did not answer).

    Malformed answers (wrong shape/types, unknown or duplicate ids, empty translations) still raise: they are never
    accepted. Only *missing* ids are tolerated here so that the caller can re-request exactly those."""
    def bad(msg: str) -> TranslationError:
        return TranslationError(ErrorKind.INVALID_RESPONSE, msg, provider="gemini")

    if not isinstance(parsed, dict) or not isinstance(parsed.get("translations"), list):
        raise bad("missing 'translations' list")
    wanted = {i.id: i for i in items}
    seen: dict[str, TranslatedItem] = {}
    for entry in parsed["translations"]:
        if not isinstance(entry, dict):
            raise bad("entry is not an object")
        eid = entry.get("id")
        if not isinstance(eid, str) or eid not in wanted:
            raise bad("unknown id")
        if eid in seen:
            raise bad("duplicate id")
        needs = entry.get("needs_translation")
        trans = entry.get("translation")
        if not isinstance(needs, bool) or not isinstance(trans, str):
            raise bad("wrong field types")
        src = entry.get("source_language")
        src = src if isinstance(src, str) and src else "und"
        original = wanted[eid].text
        if needs:
            if not trans.strip():
                raise TranslationError(ErrorKind.EMPTY_RESPONSE, "empty translation", provider="gemini")
            trans = strip_label(trans, original, target_name)
        else:
            trans = original
        fixed = entry.get("source_text")
        source_text = ""
        if wanted[eid].fix_spacing and isinstance(fixed, str) and fixed.strip():
            # accept only a pure re-spacing of the OCR text (same letters, same order) - never a rewrite
            if "".join(fixed.split()) == "".join(original.split()):
                source_text = " ".join(fixed.split())
        seen[eid] = TranslatedItem(eid, trans, needs, src, provider="gemini", source_text=source_text)
    missing = [i.id for i in items if i.id not in seen]
    return [seen[i.id] for i in items if i.id in seen], missing


def validate_response(parsed, items: list[RequestItem], target_name: str = "") -> list[TranslatedItem]:
    """Strict variant: every requested id must be present."""
    out, missing = validate_partial(parsed, items, target_name)
    if missing:
        raise TranslationError(ErrorKind.INVALID_RESPONSE, f"missing ids: {len(missing)}", provider="gemini")
    return out


class GeminiProvider(Provider):
    name = "gemini"
    label = "Gemini API"
    paid_possible = True           # a key on a billing-enabled project can incur cost
    local = False
    supports_force = True
    max_items = 40
    max_chars = 6000

    def __init__(self, client: GeminiClient, model: str = "") -> None:
        self.client = client
        self._model = model
        self.last_usage: dict = {}

    def is_configured(self) -> bool:
        return bool(self.client.api_key)

    @property
    def model_id(self) -> str:
        if not self._model:
            self._model = pick_default_model(self.client.list_models())
            if not self._model:
                raise TranslationError(ErrorKind.MODEL_UNAVAILABLE, "no usable model in list", provider="gemini")
        return self._model

    def translate_batch(self, items, target_name, target_code, cancel):
        """Returns the valid answers. Ids the model skipped are simply absent (the service re-requests them)."""
        model = self.model_id
        gen = {"temperature": 0.0, "responseMimeType": "application/json", "responseSchema": RESPONSE_SCHEMA}
        if re.search(r"gemini-2\.5-flash", model):
            gen["thinkingConfig"] = {"thinkingBudget": 0}    # known-supported on 2.5 Flash; omitted elsewhere
        body = {
            "systemInstruction": {"parts": [{"text": system_instruction(target_name)}]},
            "contents": [{"role": "user", "parts": [{"text": user_payload(items)}]}],
            "generationConfig": gen,
        }
        chars = sum(len(i.text) for i in items)
        read_timeout = min(45.0, 12.0 + chars / 250.0)           # scales with the work, never unbounded
        data = self.client.generate(model, body, timeout=(5, read_timeout))
        self.last_usage = usage_of(data)
        parsed = parse_json_text(extract_text(data))
        out, _missing = validate_partial(parsed, items, target_name)
        for o in out:
            o.provider = self.name
        return out


OPTIONS_TAG = PROMPT_VERSION
