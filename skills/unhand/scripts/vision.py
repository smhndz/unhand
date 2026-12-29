"""Standalone Vision Engine using Python stdlib HTTP (Gemini, OpenAI, Claude, Ollama)."""
from __future__ import annotations

import base64
import json
import mimetypes
import re
import urllib.error
import urllib.request
from pathlib import Path

import store as store_

DEFAULT_MODELS: dict[str, str] = {
    "gemini": "gemini-2.5-flash",
    "openai": "gpt-4o-mini",
    "claude": "claude-sonnet-4-20250514",
    "ollama": "qwen2.5vl:7b",
}

SUPPORTED_PROVIDERS = ("gemini", "openai", "claude", "ollama")

_FENCE_RE = re.compile(r"^```[a-zA-Z0-9_-]*\n(.*?)\n```$", re.DOTALL)
_LABEL_RE = re.compile(r"^\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s+(.+?)\s*$")


class VisionError(Exception):
    """Raised when a standalone vision provider request fails."""


def _encode_image(image_path: Path) -> tuple[str, str]:
    path = Path(image_path)
    try:
        raw = path.read_bytes()
    except OSError as e:
        raise VisionError(f"cannot read image {path.name}: {e}") from e
    mime, _ = mimetypes.guess_type(path.name)
    if not mime or not mime.startswith("image/"):
        if raw.startswith(b"\x89PNG\r\n\x1a\n"):
            mime = "image/png"
        elif raw.startswith(b"\xff\xd8\xff"):
            mime = "image/jpeg"
        elif raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
            mime = "image/webp"
        else:
            mime = "image/jpeg"
    return mime, base64.b64encode(raw).decode("ascii")


def _strip_fences(text: str) -> str:
    cleaned = text.strip()
    m = _FENCE_RE.match(cleaned)
    if m:
        return m.group(1).strip()
    return cleaned


def _http_json(
    url: str,
    payload: dict | None = None,
    headers: dict[str, str] | None = None,
    timeout: int = 120,
    provider: str = "vision",
) -> dict:
    if not isinstance(url, str) or not url.startswith(("http://", "https://")):
        raise VisionError(f"{provider} invalid URL scheme")
    req_headers = {"Accept": "application/json"}
    if headers:
        req_headers.update(headers)
    data = None
    method = "GET"
    if payload is not None:
        method = "POST"
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        req_headers.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(url, data=data, headers=req_headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as e:
        detail = ""
        try:
            body = e.read().decode("utf-8", errors="replace").strip()
            if body:
                detail = body[:300]
        except Exception:
            pass
        msg = f"{provider} HTTP {e.code}" + (f": {detail}" if detail else "")
        raise VisionError(msg) from e
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise VisionError(f"{provider} connection error: {e}") from e
    try:
        parsed = json.loads(raw)
    except ValueError as e:
        raise VisionError(f"{provider} returned invalid JSON") from e
    if not isinstance(parsed, dict):
        raise VisionError(f"{provider} returned unexpected response format")
    return parsed


class VisionClient:
    """Unified stdlib HTTP client for Gemini, OpenAI, Claude, and Ollama vision models."""

    def __init__(
        self,
        provider: str,
        model: str | None = None,
        api_key: str | None = None,
        base_url: str | None = None,
        timeout: int = 120,
    ):
        prov = (provider or "").strip().lower()
        if prov not in SUPPORTED_PROVIDERS:
            raise VisionError(f"unsupported vision provider: {provider}")
        self.provider = prov
        self.model = (model or "").strip() or DEFAULT_MODELS[prov]
        self.api_key = (api_key or "").strip() or None
        self.base_url = (base_url or "").strip() or None
        self.timeout = int(timeout)
        if self.provider != "ollama" and not self.api_key:
            raise VisionError(f"missing API key for {self.provider}")

    def _complete(self, prompt: str, images: list[Path] | None = None) -> str:
        encoded = [_encode_image(p) for p in (images or [])]
        if self.provider == "gemini":
            return self._call_gemini(prompt, encoded)
        if self.provider == "openai":
            return self._call_openai(prompt, encoded)
        if self.provider == "claude":
            return self._call_claude(prompt, encoded)
        return self._call_ollama(prompt, encoded)

    def _call_gemini(self, prompt: str, encoded: list[tuple[str, str]]) -> str:
        base = (self.base_url or "https://generativelanguage.googleapis.com").rstrip("/")
        url = f"{base}/v1beta/models/{self.model}:generateContent"
        parts: list[dict] = [{"text": prompt}]
        for mime, b64 in encoded:
            parts.append({"inline_data": {"mime_type": mime, "data": b64}})
        data = _http_json(
            url,
            payload={"contents": [{"parts": parts}]},
            headers={"x-goog-api-key": self.api_key or ""},
            timeout=self.timeout,
            provider="gemini",
        )
        try:
            cand_parts = data["candidates"][0]["content"]["parts"]
            text = "".join(p.get("text", "") for p in cand_parts if isinstance(p, dict))
        except (KeyError, IndexError, TypeError) as e:
            raise VisionError("gemini response missing text content") from e
        if not text.strip():
            raise VisionError("gemini returned empty text")
        return text

    def _call_openai(self, prompt: str, encoded: list[tuple[str, str]]) -> str:
        base = (self.base_url or "https://api.openai.com/v1").rstrip("/")
        url = base if base.endswith("/chat/completions") else f"{base}/chat/completions"
        content: list[dict] = [{"type": "text", "text": prompt}]
        for mime, b64 in encoded:
            content.append({"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}})
        data = _http_json(
            url,
            payload={"model": self.model, "messages": [{"role": "user", "content": content}]},
            headers={"Authorization": f"Bearer {self.api_key}"},
            timeout=self.timeout,
            provider="openai",
        )
        try:
            msg_content = data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as e:
            raise VisionError("openai response missing message content") from e
        if isinstance(msg_content, list):
            text = "".join(b.get("text", "") for b in msg_content if isinstance(b, dict))
        elif isinstance(msg_content, str):
            text = msg_content
        else:
            raise VisionError("openai returned unexpected content type")
        if not text.strip():
            raise VisionError("openai returned empty text")
        return text

    def _call_claude(self, prompt: str, encoded: list[tuple[str, str]]) -> str:
        base = (self.base_url or "https://api.anthropic.com").rstrip("/")
        if base.endswith("/v1/messages"):
            url = base
        elif base.endswith("/v1"):
            url = f"{base}/messages"
        else:
            url = f"{base}/v1/messages"
        content: list[dict] = []
        for mime, b64 in encoded:
            content.append(
                {
                    "type": "image",
                    "source": {"type": "base64", "media_type": mime, "data": b64},
                }
            )
        content.append({"type": "text", "text": prompt})
        data = _http_json(
            url,
            payload={
                "model": self.model,
                "max_tokens": 4096,
                "messages": [{"role": "user", "content": content}],
            },
            headers={
                "x-api-key": self.api_key or "",
                "anthropic-version": "2023-06-01",
            },
            timeout=self.timeout,
            provider="claude",
        )
        try:
            blocks = data["content"]
            text = "".join(
                b.get("text", "")
                for b in blocks
                if isinstance(b, dict) and b.get("type") == "text"
            )
        except (KeyError, TypeError) as e:
            raise VisionError("claude response missing text content") from e
        if not text.strip():
            raise VisionError("claude returned empty text")
        return text

    def _call_ollama(self, prompt: str, encoded: list[tuple[str, str]]) -> str:
        base = (self.base_url or "http://127.0.0.1:11434").rstrip("/")
        url = f"{base}/api/chat"
        message: dict = {"role": "user", "content": prompt}
        if encoded:
            message["images"] = [b64 for _, b64 in encoded]
        data = _http_json(
            url,
            payload={"model": self.model, "stream": False, "messages": [message]},
            timeout=self.timeout,
            provider="ollama",
        )
        try:
            text = data["message"]["content"]
        except (KeyError, TypeError) as e:
            raise VisionError("ollama response missing message content") from e
        if not isinstance(text, str) or not text.strip():
            raise VisionError("ollama returned empty text")
        return text

    def transcribe_handwriting(
        self,
        image_path: Path,
        practice_text: str | None = None,
        keep_diacritics: bool = False,
        retry_hint: str | None = None,
    ) -> str:
        lines = [
            "Transcribe every handwritten line in this photo.",
            "Output ONLY the transcribed text: one output line for each handwritten line, exactly as written, including spelling and punctuation.",
            "Do not add explanations, numbering, or markdown code fences.",
        ]
        if keep_diacritics:
            lines.append("Preserve Arabic diacritics (tashkeel / vowel marks and tanween) exactly where written.")
        else:
            lines.append("Leave out Arabic vowel marks (tashkeel) and tanween.")
        if practice_text:
            lines.append(
                "Reference text that the writer copied line by line (verify each line against the photo and keep the exact lines actually written):\n"
                + practice_text.strip()
            )
        if retry_hint:
            lines.append(
                f"IMPORTANT CORRECTION: A previous transcription failed alignment with this error: {retry_hint}. "
                "Carefully recount the physical handwritten lines in the photo and ensure the number of output lines matches exactly."
            )
        prompt = "\n\n".join(lines)
        return _strip_fences(self._complete(prompt, [Path(image_path)]))

    def transcribe_document(self, image_paths: list[Path]) -> str:
        paths = [Path(p) for p in image_paths]
        if not paths:
            raise VisionError("no document images provided")
        prompt = (
            "Read all text from these document page image(s) in natural reading order and return ONLY the extracted text.\n"
            "Formatting rules:\n"
            "- Write mathematical equations as LaTeX between $ ... $ (inline) or $$ ... $$ (display).\n"
            "- Write tables as Markdown rows using | col1 | col2 | (use < for horizontal merge and ^ for vertical merge if cells are merged).\n"
            "- Prefix centered headings or lines with [center] .\n"
            "- Put --- new page --- between separate pages.\n"
            "- Do not wrap the output in markdown code fences or add commentary."
        )
        return _strip_fences(self._complete(prompt, paths))

    def detect_diagram_labels(
        self,
        image_path: Path,
        width: int,
        height: int,
    ) -> list[tuple[int, int, int, int, str]]:
        prompt = (
            f"Find every text word or label in this diagram image ({width} x {height} pixels).\n"
            "Output ONE line per label in the exact format:\n"
            "left,top,right,bottom text\n"
            "where left,top,right,bottom are integer pixel coordinates tightly bounding the text, followed by a space and the exact text.\n"
            "Ignore shapes, lines, and arrows. If there are no words in the image, output only: -\n"
            "Output nothing else."
        )
        raw = _strip_fences(self._complete(prompt, [Path(image_path)]))
        if not raw or raw.strip() == "-":
            return []
        out: list[tuple[int, int, int, int, str]] = []
        for line in raw.splitlines():
            m = _LABEL_RE.match(line)
            if not m:
                continue
            x0, y0, x1, y1 = (int(m.group(i)) for i in range(1, 5))
            label = m.group(5).strip()
            if label and x1 > x0 and y1 > y0:
                out.append((x0, y0, x1, y1, label))
        return out

    def test_connection(self) -> dict:
        self._complete("Reply with OK.", [])
        return {"ok": True, "provider": self.provider, "model": self.model}


def ollama_models(base_url: str = "http://127.0.0.1:11434", timeout: int = 10) -> list[str]:
    """Query Ollama /api/tags and return installed model names."""
    base = (base_url or "http://127.0.0.1:11434").rstrip("/")
    data = _http_json(f"{base}/api/tags", payload=None, timeout=timeout, provider="ollama")
    raw_models = data.get("models")
    if not isinstance(raw_models, list):
        return []
    return [m["name"] for m in raw_models if isinstance(m, dict) and isinstance(m.get("name"), str) and m["name"]]


def from_store() -> VisionClient | None:
    """Build a VisionClient from store.settings() and store.secrets(), or return None if unconfigured."""
    cfg = store_.settings()
    sec = store_.secrets()
    provider = (cfg.get("vision_provider") or "").strip().lower()
    if provider not in SUPPORTED_PROVIDERS:
        return None
    model = (cfg.get("vision_model") or "").strip() or DEFAULT_MODELS[provider]
    if provider == "ollama":
        ollama_url = (sec.get("ollama_url") or cfg.get("ollama_url") or "http://127.0.0.1:11434").strip()
        if not ollama_url or not model:
            return None
        return VisionClient("ollama", model=model, base_url=ollama_url)
    api_key = (sec.get(f"{provider}_api_key") or "").strip()
    if not api_key:
        return None
    base_url = None
    if provider == "openai":
        base_url = (cfg.get("openai_base_url") or sec.get("openai_base_url") or "").strip() or None
    return VisionClient(provider, model=model, api_key=api_key, base_url=base_url)
