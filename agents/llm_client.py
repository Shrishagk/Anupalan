"""
Shared LLM abstraction used by the Translator, Impact Analyzer, and Sentinel agents.

Per the updated tech stack ("LLM (GPT-5.5/Gemini) + Prompt Engineering"), this wraps
either an OpenAI-compatible model or Gemini behind one interface, chosen with
LLM_PROVIDER. Nothing here hardcodes a model name - point LLM_MODEL at whatever you
actually have access to.

Both provider SDKs are imported lazily (inside the methods that need them), so this
module - and anything that imports it - stays importable even before you've decided
which provider to install.
"""
from __future__ import annotations

import json
import logging
import os
import time
from typing import Any, Optional

logger = logging.getLogger("anupalan.llm_client")


class LLMError(RuntimeError):
    """Raised when an LLM call fails after all retries, or returns unparseable output."""


class LLMClient:
    def __init__(self, provider: Optional[str] = None, model: Optional[str] = None,
                 api_key: Optional[str] = None, temperature: float = 0.0,
                 max_retries: int = 3):
        self.provider = (provider or os.getenv("LLM_PROVIDER", "openai")).lower()
        self.model = model or os.getenv("LLM_MODEL", self._default_model())
        self.api_key = api_key or os.getenv(
            "OPENAI_API_KEY" if self.provider == "openai" else "GEMINI_API_KEY"
        )
        self.temperature = temperature
        self.max_retries = max_retries

    def _default_model(self) -> str:
        # Sensible fallbacks only - override with LLM_MODEL in your .env.
        return "gpt-4o" if self.provider == "openai" else "gemini-1.5-pro"

    def extract_json(self, system_prompt: str, user_prompt: str,
                      json_schema: Optional[dict] = None) -> dict:
        """
        Calls the configured LLM and returns parsed JSON matching `json_schema` (when
        the provider supports schema-constrained output) or plain JSON-mode otherwise.
        Retries with backoff on transient failures and on malformed JSON.
        """
        last_error: Optional[Exception] = None
        for attempt in range(1, self.max_retries + 1):
            try:
                raw = self._call(system_prompt, user_prompt, json_schema)
                return self._parse_json(raw)
            except Exception as exc:  # noqa: BLE001 - retry broadly, surface on final failure
                last_error = exc
                logger.warning("LLM call failed (attempt %d/%d): %s", attempt, self.max_retries, exc)
                if attempt < self.max_retries:
                    time.sleep(min(2 ** attempt, 8))
        raise LLMError(f"LLM call failed after {self.max_retries} attempts: {last_error}")

    def _call(self, system_prompt: str, user_prompt: str, json_schema: Optional[dict]) -> str:
        if self.provider == "openai":
            return self._call_openai(system_prompt, user_prompt, json_schema)
        if self.provider == "gemini":
            return self._call_gemini(system_prompt, user_prompt, json_schema)
        raise LLMError(f"Unsupported LLM_PROVIDER: {self.provider!r} (expected 'openai' or 'gemini')")

    def _call_openai(self, system_prompt: str, user_prompt: str, json_schema: Optional[dict]) -> str:
        try:
            from openai import OpenAI
        except ImportError as exc:
            raise LLMError("openai package not installed - pip install openai") from exc

        client = OpenAI(api_key=self.api_key)
        if json_schema is None:
            response_format: dict[str, Any] = {"type": "json_object"}
        else:
            response_format = {
                "type": "json_schema",
                "json_schema": {"name": "extraction", "schema": json_schema, "strict": True},
            }
        completion = client.chat.completions.create(
            model=self.model,
            temperature=self.temperature,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            response_format=response_format,
        )
        return completion.choices[0].message.content

    def _call_gemini(self, system_prompt: str, user_prompt: str, json_schema: Optional[dict]) -> str:
        try:
            import google.generativeai as genai
        except ImportError as exc:
            raise LLMError(
                "google-generativeai package not installed - pip install google-generativeai"
            ) from exc

        genai.configure(api_key=self.api_key)
        model = genai.GenerativeModel(self.model, system_instruction=system_prompt)
        generation_config: dict[str, Any] = {
            "temperature": self.temperature,
            "response_mime_type": "application/json",
        }
        if json_schema is not None:
            generation_config["response_schema"] = json_schema
        response = model.generate_content(user_prompt, generation_config=generation_config)
        return response.text

    @staticmethod
    def _parse_json(raw: str) -> dict:
        raw = raw.strip()
        if raw.startswith("```"):
            raw = raw.strip("`")
            if raw.lower().startswith("json"):
                raw = raw[4:]
            raw = raw.strip()
        return json.loads(raw)
