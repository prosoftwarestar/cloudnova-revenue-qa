"""NL -> SQL with an OpenAI chat model (llm mode, specs/03)."""
from __future__ import annotations

import json
from pathlib import Path

from .golden import GOLDEN

PROMPT_PATH = Path(__file__).parent / "prompts" / "sql_system.md"
EXAMPLE_PARAMS = {"year": 2024, "month": 1, "n": 5}


class LLMError(RuntimeError):
    pass


def build_system_prompt(schema: str) -> str:
    examples = "\n\n".join(
        f"Q: {g.example_question}\nSQL:\n{g.build_sql(EXAMPLE_PARAMS)}" for g in GOLDEN.values()
    )
    return PROMPT_PATH.read_text(encoding="utf-8").format(schema=schema, examples=examples)


class SQLGenerator:
    def __init__(self, api_key: str, model: str):
        from openai import OpenAI  # imported lazily so offline mode needs no SDK config

        self.client = OpenAI(api_key=api_key, timeout=60)
        self.model = model

    def generate(self, question: str, system_prompt: str, previous_error: str | None = None,
                 previous_sql: str | None = None) -> dict:
        messages = [{"role": "system", "content": system_prompt}, {"role": "user", "content": question}]
        if previous_error:
            messages.append({"role": "assistant", "content": json.dumps({"sql": previous_sql})})
            messages.append({"role": "user", "content": f"That query failed with: {previous_error}\nReturn a corrected JSON object."})
        try:
            resp = self.client.chat.completions.create(
                model=self.model,
                messages=messages,
                response_format={"type": "json_object"},
            )
        except Exception as exc:  # network / auth / rate limit
            raise LLMError(f"OpenAI request failed: {type(exc).__name__}: {exc}") from exc
        content = resp.choices[0].message.content or ""
        try:
            data = json.loads(content)
        except json.JSONDecodeError as exc:
            raise LLMError(f"model did not return JSON: {content[:200]!r}") from exc
        if not isinstance(data, dict) or "sql" not in data:
            raise LLMError(f"model JSON missing 'sql': {content[:200]!r}")
        usage = getattr(resp, "usage", None)
        data["_usage"] = {"prompt_tokens": getattr(usage, "prompt_tokens", None),
                          "completion_tokens": getattr(usage, "completion_tokens", None)}
        return data
