"""State scoped to a single orchestration; caches belong to one server instance."""

import asyncio
import hashlib
import json
import re
from contextvars import ContextVar
from time import monotonic

import httpx

observer = ContextVar("observer", default=None)
cache_scope = ContextVar("cache_scope", default=None)
current_agent = ContextVar("current_agent", default=None)


def emit(kind, **fields):
    sink = observer.get()
    if sink:
        sink({"kind": kind, **fields})


def _report_progress(message, phase=False):
    agent = current_agent.get()
    if not agent:
        return
    emit("note", agent=agent, message=message)
    if phase:
        emit("progress", agent=agent, message=message)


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


def unwrap_list(data):
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        for key in ("results", "data", "items", "output", "rows"):
            if isinstance(data.get(key), list):
                return data[key]
        list_values = [v for v in data.values() if isinstance(v, list)]
        if len(list_values) == 1:
            return list_values[0]
    return data


def _strip_code_fence(text):
    stripped = text.strip()
    match = re.match(r"^```(?:json)?\s*(.*?)\s*```$", stripped, re.DOTALL | re.IGNORECASE)
    return match.group(1) if match else stripped


def _openai_body(model, body, stream=False):
    system_parts = body.get("systemInstruction", {}).get("parts", [])
    system_text = "\n".join(p.get("text", "") for p in system_parts).strip()
    config = body.get("generationConfig", {})
    schema = config.get("responseSchema")
    if schema:
        hint = (
            "Balas HANYA dengan JSON array valid tanpa teks tambahan atau blok markdown, "
            f"mengikuti skema JSON ini: {json.dumps(schema, ensure_ascii=False)}"
        )
        system_text = f"{system_text}\n{hint}".strip()
    messages = [{"role": "system", "content": system_text}] if system_text else []
    for entry in body.get("contents", []):
        role = "assistant" if entry.get("role") == "model" else "user"
        text = "".join(p.get("text", "") for p in entry.get("parts", []))
        messages.append({"role": role, "content": text})
    payload = {
        "model": model,
        "temperature": config.get("temperature", 0.1),
        "messages": messages,
    }
    if stream:
        payload["stream"] = True
        payload["stream_options"] = {"include_usage": True}
    return payload


def _emit_usage(model, usage, elapsed):
    agent = current_agent.get()
    if not agent:
        return
    u = usage if isinstance(usage, dict) else {}
    emit(
        "usage",
        agent=agent,
        model=model,
        prompt_tokens=int(u.get("prompt_tokens") or 0),
        completion_tokens=int(u.get("completion_tokens") or 0),
        total_tokens=int(u.get("total_tokens") or 0),
        seconds=round(elapsed, 2),
    )


async def _stream_openai(client, url, headers, payload, model):
    started = monotonic()
    last_emit = started
    phase = "connect"
    reasoning_chars = 0
    content_chars = 0
    content_parts = []
    finish_reason = None
    usage = None
    _report_progress(f"Menghubungi {model}…", phase=True)
    async with client.stream("POST", url, headers=headers, json=payload) as resp:
        if resp.status_code != 200:
            raw = await resp.aread()
            return httpx.Response(resp.status_code, content=raw, headers=resp.headers)
        ctype = resp.headers.get("content-type", "").lower()
        if "text/event-stream" not in ctype:
            raw = await resp.aread()
            out = httpx.Response(resp.status_code, content=raw, headers=resp.headers)
            try:
                usage = out.json().get("usage")
            except ValueError:
                usage = None
            _emit_usage(model, usage, monotonic() - started)
            return out
        async for line in resp.aiter_lines():
            if not line or line.startswith(":") or not line.startswith("data:"):
                continue
            data = line[5:].strip()
            if data == "[DONE]":
                break
            try:
                chunk = json.loads(data)
            except ValueError:
                continue
            if "error" in chunk:
                return httpx.Response(502, json=chunk)
            if isinstance(chunk.get("usage"), dict):
                usage = chunk["usage"]
            choices = chunk.get("choices") or []
            if not choices:
                continue
            choice = choices[0]
            if choice.get("finish_reason"):
                finish_reason = choice["finish_reason"]
            delta = choice.get("delta") or {}
            reasoning = delta.get("reasoning_content") or delta.get("reasoning") or ""
            text = delta.get("content") or ""
            now = monotonic()
            elapsed = int(now - started)
            if reasoning:
                reasoning_chars += len(reasoning)
                if phase != "thinking":
                    phase = "thinking"
                    last_emit = now
                    _report_progress(
                        f"Sedang berpikir · {elapsed} dtk (~{reasoning_chars} karakter)",
                        phase=True,
                    )
                elif now - last_emit >= 1.5:
                    last_emit = now
                    _report_progress(
                        f"Sedang berpikir · {elapsed} dtk (~{reasoning_chars} karakter)"
                    )
            if text:
                content_parts.append(text)
                content_chars += len(text)
                if phase != "writing":
                    phase = "writing"
                    last_emit = now
                    _report_progress(
                        f"Menyusun jawaban · {elapsed} dtk ({content_chars} karakter)",
                        phase=True,
                    )
                elif now - last_emit >= 1.5:
                    last_emit = now
                    _report_progress(
                        f"Menyusun jawaban · {elapsed} dtk ({content_chars} karakter)"
                    )
    _emit_usage(model, usage, monotonic() - started)
    result_payload = {
        "choices": [
            {
                "finish_reason": finish_reason,
                "message": {"content": "".join(content_parts)},
            }
        ]
    }
    if usage:
        result_payload["usage"] = usage
    return httpx.Response(200, json=result_payload)


def gemini_json(response):
    try:
        payload = response.json()
        if "choices" in payload:
            choice = payload["choices"][0]
            reason = choice.get("finish_reason")
            if reason == "length":
                raise GeminiResponseError(
                    "Respons Gemini terpotong karena batas token. Coba dengan lebih sedikit sumber."
                )
            if reason not in (None, "stop"):
                raise GeminiResponseError(
                    "Gemini berhenti sebelum menghasilkan jawaban lengkap."
                )
            content = choice.get("message", {}).get("content", "")
            if isinstance(content, list):
                content = "".join(
                    p.get("text", "") for p in content if isinstance(p, dict)
                )
            return json.loads(_strip_code_fence(content))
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


def _retry_after(response, default_delay):
    header = response.headers.get("retry-after", "").strip()
    try:
        return min(max(float(header), 0.5), 15.0)
    except ValueError:
        return default_delay


async def gemini_call(
    client,
    model,
    secret,
    body,
    base_url=None,
    *,
    retry_429=False,
    fallback_model=None,
):
    target_base = (base_url or "").strip().rstrip("/")
    memo, key, cached = lookup(
        "Gemini", target_base, model, secret.get_secret_value(), body
    )
    if cached is not None:
        return cached
    models_to_try = [model]
    if fallback_model and fallback_model != model:
        models_to_try.append(fallback_model)
    retryable = {502, 503, 504} | ({429} if retry_429 else set())
    response = None
    for m_idx, active_model in enumerate(models_to_try):
        if m_idx > 0:
            emit("recovery", service="Gemini")
            _report_progress(f"Mencoba model cadangan {active_model}…", phase=True)
        if target_base:
            url = f"{target_base}/chat/completions"
            headers = {"Authorization": f"Bearer {secret.get_secret_value()}"}
            payload = _openai_body(active_model, body, stream=True)
        else:
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{active_model}:generateContent"
            headers = {"x-goog-api-key": secret.get_secret_value()}
            payload = body
        for attempt in range(2):
            started = monotonic()
            try:
                response = (
                    await _stream_openai(client, url, headers, payload, active_model)
                    if target_base
                    else await client.post(url, headers=headers, json=payload)
                )
            except (httpx.ConnectError, httpx.ConnectTimeout):
                if attempt == 0:
                    emit("recovery", service="Gemini")
                    await asyncio.sleep(1.5)
                    continue
                if m_idx < len(models_to_try) - 1:
                    break
                raise
            else:
                if not target_base and response.status_code == 200:
                    _emit_usage(active_model, None, monotonic() - started)
                if response.status_code not in retryable:
                    if memo and response.status_code == 200:
                        try:
                            valid = isinstance(unwrap_list(gemini_json(response)), list)
                        except GeminiResponseError:
                            valid = False
                        if valid:
                            # Cache only the response data, never the request with auth headers.
                            memo.put(key, httpx.Response(200, json=response.json()))
                    return response
                if attempt == 0:
                    emit("recovery", service="Gemini")
                    delay = (
                        _retry_after(response, 2.0)
                        if response.status_code == 429
                        else 1.5
                    )
                    await asyncio.sleep(delay)
                    continue
                break
    return response
