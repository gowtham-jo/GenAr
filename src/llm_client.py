"""
llm_client.py — Thin wrapper around the Claude API for section-text
generation. Deliberately minimal: one method, one purpose. All grounding
and safety instructions live in the prompt templates (prompts/), not here.

Requires the ANTHROPIC_API_KEY environment variable to be set. Model name
is configurable via CLAUDE_MODEL (defaults to a current Claude model) so
swapping models is a config change, not a code change.
"""

from __future__ import annotations

import os


DEFAULT_MODEL = os.environ.get("CLAUDE_MODEL", "claude-sonnet-4-5")


class LLMUnavailableError(RuntimeError):
    pass


class ClaudeSectionWriter:
    def __init__(self, model: str = DEFAULT_MODEL, max_tokens: int = 1024, temperature: float = 0.2):
        self.model = model
        self.max_tokens = max_tokens
        self.temperature = temperature
        self._client = None

    def _get_client(self):
        if self._client is not None:
            return self._client
        api_key = os.environ.get("ANTHROPIC_API_KEY")
        if not api_key:
            raise LLMUnavailableError(
                "ANTHROPIC_API_KEY is not set. Export it before running the "
                "pipeline, e.g.: export ANTHROPIC_API_KEY=sk-ant-..."
            )
        try:
            import anthropic
        except ImportError as e:
            raise LLMUnavailableError(
                "The 'anthropic' package is not installed. Run: pip install anthropic"
            ) from e
        self._client = anthropic.Anthropic(api_key=api_key)
        return self._client

    def generate_section(self, system_prompt: str, user_prompt: str) -> str:
        client = self._get_client()
        response = client.messages.create(
            model=self.model,
            max_tokens=self.max_tokens,
            temperature=self.temperature,
            system=system_prompt,
            messages=[{"role": "user", "content": user_prompt}],
        )
        text_blocks = [b.text for b in response.content if getattr(b, "type", None) == "text"]
        return "\n".join(text_blocks).strip()
