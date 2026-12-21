"""State scoped to a single orchestration; caches belong to one server instance."""

import asyncio
import hashlib
import json
from contextvars import ContextVar
from time import monotonic

import httpx

observer = ContextVar("observer", default=None)
cache_scope = ContextVar("cache_scope", default=None)


def emit(kind, **fields):
    sink = observer.get()
    if sink:
        sink({"kind": kind, **fields})


class Memo:
    def __init__(self):
        self.entries = {}

    def clear(self, sid):
        self.entries = {k: v for k, v in self.entries.items() if k[0] != sid}

    def peek(self, key):
        now = monotonic()
        self.entries = {k: v for k, v in self.entries.items() if v[0] > now}
        if key in self.entries:
            emit("cache", service=key[2])
            return self.entries[key][1]

    def put(self, key, value):
        if len(self.entries) >= 256:
            del self.entries[min(self.entries, key=lambda k: self.entries[k][0])]
        self.entries[key] = (monotonic() + 900, value)


def lookup(service, *parts):
    scope = cache_scope.get()
    if not scope:
        return None, None, None
    memo, sid, mode = scope
    digest = hashlib.sha256(json.dumps(parts, sort_keys=True).encode()).digest()
    key = (sid, mode, service, digest)
    return memo, key, memo.peek(key)


class GeminiResponseError(ValueError):
    pass


def gemini_json(response):
    try:
        payload = response.json()
        blocked = payload.get("promptFeedback", {}).get("blockReason")
        if blocked:
            raise GeminiResponseError(
                "Gemini memblokir permintaan. Periksa isi instruksi dan cuplikan."
            )
        candidate = payload.get("candidates", [{}])[0]
        reason = candidate.get("finishReason")
        if reason == "MAX_TOKENS":
            raise GeminiResponseError(
                "Respons Gemini terpotong karena batas token. Coba dengan lebih sedikit sumber."
            )
        if reason not in (None, "STOP"):
            raise GeminiResponseError(
                "Gemini berhenti sebelum menghasilkan jawaban lengkap."
            )
        parts = candidate.get("content", {}).get("parts", [])
        output = "".join(
            part.get("text", "") for part in parts if not part.get("thought")
        )
        return json.loads(output)
    except GeminiResponseError:
        raise
    except (ValueError, TypeError, KeyError, IndexError, AttributeError):
        raise GeminiResponseError(
            "Gemini mengirim respons kosong atau JSON tidak valid."
        ) from None


def gemini_http_message(status):
    hints = {
        404: "Periksa GEMINI_MODEL dan akses model.",
        429: "Periksa batas permintaan dan kuota.",
        503: "Layanan atau model sedang tidak tersedia. Tunggu sebentar atau pilih model lain yang dapat diakses.",
    }
    return f"Gemini HTTP {status}. {hints.get(status, 'Permintaan tidak berhasil.')}"


async def gemini_call(client, model, secret, body):
    memo, key, cached = lookup("Gemini", model, secret.get_secret_value(), body)
    if cached is not None:
        return cached
    for attempt in range(2):
        try:
            response = await client.post(
                f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                headers={"x-goog-api-key": secret.get_secret_value()},
                json=body,
            )
        except (httpx.ConnectError, httpx.ConnectTimeout):
            if attempt:
                raise
        else:
            if response.status_code not in {502, 503, 504} or attempt:
                if memo and response.status_code == 200:
                    try:
                        valid = isinstance(gemini_json(response), list)
                    except GeminiResponseError:
                        valid = False
                    if valid:
                        # Cache only the response data, never the request with auth headers.
                        memo.put(key, httpx.Response(200, json=response.json()))
                return response
        emit("recovery", service="Gemini")
        await asyncio.sleep(1.5)
