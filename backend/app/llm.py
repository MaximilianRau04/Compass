"""One chat call without tools to a model of the user's choice, over plain HTTP.

Two formats: Ollama's own /api/chat, and the OpenAI compatible /chat/completions that OpenRouter,
LM Studio, llama.cpp and most providers offer.
"""

import http.client
import json
import re
import urllib.error
import urllib.request
from dataclasses import dataclass, field

from app.config import get_settings

THINKING = re.compile(r"<think>.*?</think>", re.DOTALL)


class LLMError(Exception):
    """The model gave no usable answer. `retry` says whether trying later can help."""

    def __init__(self, message: str, retry: bool):
        super().__init__(message)
        self.retry = retry


@dataclass(frozen=True)
class Model:
    url: str
    name: str
    openai: bool
    api_key: str = field(default="", repr=False)


def ollama(url: str, name: str) -> Model:
    """OLLAMA_URL; with /v1 at the end it is another local server, e.g. LM Studio or llama.cpp."""
    url = url.strip().rstrip("/")
    return Model(url, name, openai=url.endswith("/v1"))


def for_routines() -> Model:
    """LLM_URL if set, else the local model. Mail triage does not use this: "local" there promises
    that the mail text stays on the machine."""
    s = get_settings()
    if not s.llm_url.strip():
        return ollama(s.ollama_url, s.ollama_model)
    if not s.llm_model.strip():
        raise LLMError("LLM_MODEL is not set", retry=False)
    return Model(s.llm_url.strip().rstrip("/"), s.llm_model.strip(), True, s.llm_api_key.strip())


def context_size(chars: int) -> int:
    """Context for a prompt of that length plus the answer. Ollama cuts a prompt that does not fit
    without an error. Doubling steps, because it reloads the model for every new size."""
    needed, size = chars // 3 + 1500, 4096
    while size < needed:
        size *= 2
    return size


def chat(
    model: Model, system: str, user: str, schema: dict | None = None, timeout: int = 600
) -> str:
    """The answer as text, or as JSON when a schema is given."""
    body: dict = {
        "model": model.name,
        "stream": False,
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
    }
    if model.openai:
        path = "/chat/completions"
        if schema:
            body["temperature"] = 0
            body["response_format"] = {
                "type": "json_schema",
                "json_schema": {"name": "answer", "schema": schema},
            }
    else:
        path = "/api/chat"
        body["think"] = False
        body["options"] = {"num_ctx": context_size(len(system) + len(user))}
        if schema:
            body["format"] = schema
            body["options"]["temperature"] = 0
    # Some providers block the default agent of urllib.
    headers = {"Content-Type": "application/json", "User-Agent": "Compass"}
    if model.api_key:
        headers["Authorization"] = f"Bearer {model.api_key}"
    request = urllib.request.Request(
        model.url + path, data=json.dumps(body).encode(), headers=headers
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read()
    except urllib.error.HTTPError as exc:
        detail = exc.read(300).decode(errors="replace")
        raise LLMError(f"model answered HTTP {exc.code}: {detail}", retry=True) from exc
    except (OSError, http.client.HTTPException) as exc:
        raise LLMError(f"model not reachable: {exc}"[:300], retry=True) from exc
    try:
        answer = json.loads(raw)
        choice = answer["choices"][0] if model.openai else answer
        text = choice["message"]["content"] or ""
        reason = choice.get("finish_reason" if model.openai else "done_reason")
    except (KeyError, IndexError, TypeError, AttributeError, ValueError) as exc:
        # OpenRouter reports some provider errors with status 200.
        detail = raw[:300].decode(errors="replace")
        raise LLMError(f"unexpected answer of the model: {detail}", retry=False) from exc
    if reason == "length":
        raise LLMError("the answer of the model was cut off", retry=False)
    return THINKING.sub("", text).strip()
