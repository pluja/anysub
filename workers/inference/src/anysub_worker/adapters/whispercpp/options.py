from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from anysub_worker.options import MAX_LINE_LENGTH, PROMPT, BooleanOption

ALIGNMENT = BooleanOption(
    name="alignment", default=True, description="Refine segments to word-level timestamps."
)
OPTIONS = (ALIGNMENT, MAX_LINE_LENGTH, PROMPT)


@dataclass(frozen=True)
class TranscriptionOptions:
    alignment: bool
    max_line_length: int
    prompt: str | None


def options_schema() -> dict[str, Any]:
    return {
        "type": "object",
        "properties": {option.name: option.schema() for option in OPTIONS},
        "additionalProperties": False,
    }


def parse_options(options: dict[str, Any]) -> TranscriptionOptions:
    return TranscriptionOptions(
        alignment=ALIGNMENT.parse(options),
        max_line_length=MAX_LINE_LENGTH.parse(options),
        prompt=PROMPT.parse(options),
    )
