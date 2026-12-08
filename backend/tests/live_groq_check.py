"""Live Groq smoke test for GitHub Actions.

Requires GROQ_API_KEY in the Actions environment. Never prints the credential.
"""
from __future__ import annotations

import os
import sys
import requests

BASE_URL = "https://api.groq.com/openai/v1"
API_KEY = os.environ.get("GROQ_API_KEY", "").strip()
MODEL = os.environ.get("GROQ_MODEL", "openai/gpt-oss-20b").strip()
TIMEOUT = 30


def fail(message: str, code: int = 1) -> None:
    print(f"::error::{message}")
    raise SystemExit(code)


def main() -> None:
    if not API_KEY:
        fail("GROQ_API_KEY is not configured in GitHub Actions repository secrets.")

    headers = {
        "Authorization": f"Bearer {API_KEY}",
        "Content-Type": "application/json",
        "User-Agent": "hyperGames-live-provider-check/1.0",
    }

    print("Checking Groq authentication and model access...")
    try:
        response = requests.get(f"{BASE_URL}/models", headers=headers, timeout=TIMEOUT)
    except requests.RequestException as exc:
        fail(f"Could not reach Groq /models ({type(exc).__name__}).")

    if response.status_code != 200:
        # Do not print response bodies: providers may echo request metadata.
        fail(f"Groq /models returned HTTP {response.status_code}; check key permissions and account access.")

    try:
        payload = response.json()
        models = {
            str(item["id"])
            for item in payload.get("data", [])
            if isinstance(item, dict) and item.get("id")
        }
    except (ValueError, AttributeError, TypeError):
        fail("Groq /models returned an invalid JSON response.")

    print(f"Authentication OK. Models visible: {len(models)}")
    if MODEL not in models:
        fail(f"Configured model '{MODEL}' is not available to this Groq account.")

    print(f"Sending a real chat completion to model: {MODEL}")
    try:
        response = requests.post(
            f"{BASE_URL}/chat/completions",
            headers=headers,
            json={
                "model": MODEL,
                "messages": [
                    {
                        "role": "user",
                        "content": (
                            "You are validating the hyperGames game-authoring pipeline. "
                            "Reply briefly to confirm that you received this request."
                        ),
                    }
                ],
                "max_tokens": 32,
                "temperature": 0,
            },
            timeout=TIMEOUT,
        )
    except requests.RequestException as exc:
        fail(f"Groq chat completion request failed ({type(exc).__name__}).")

    if response.status_code != 200:
        fail(f"Groq /chat/completions returned HTTP {response.status_code}.")

    try:
        result = response.json()
        choice = result["choices"][0]
        message = choice["message"]
        content = message.get("content")
        reasoning = message.get("reasoning")
        finish_reason = choice.get("finish_reason")
    except (ValueError, KeyError, IndexError, TypeError):
        fail("Groq returned HTTP 200 but an incompatible chat-completion payload.")

    has_text = isinstance(content, str) and bool(content.strip())
    has_reasoning = isinstance(reasoning, str) and bool(reasoning.strip())
    if not (has_text or has_reasoning) or not finish_reason:
        fail("Groq returned HTTP 200, but the completion had no usable model output or finish reason.")

    print("LIVE_GROQ_VALIDATION_OK")
    print(f"Provider: Groq | Model: {MODEL} | Completion: received (finish_reason={finish_reason})")


if __name__ == "__main__":
    main()
