"""Incremental stream parser that separates natural prose from optional <<<UI_CARD>>> JSON."""
import json
import re
from typing import Any, Literal, Optional
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator


CARD_START = "<<<UI_CARD>>>"
CARD_END = "<<<END_UI_CARD>>>"


class ChoiceOption(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: str
    label: str


class ChoicePillsCard(BaseModel):
    model_config = ConfigDict(extra="ignore")

    type: Literal["choice_pills"] = "choice_pills"
    prompt: str = ""
    allow_free_text: bool = True
    options: list[ChoiceOption] = Field(min_length=2, max_length=4)

    @field_validator("prompt", mode="before")
    @classmethod
    def _clean_prompt(cls, value: Any) -> str:
        return str(value or "").strip()[:120]

    @field_validator("options", mode="before")
    @classmethod
    def _normalize_options(cls, raw_options: Any) -> list[dict[str, str]]:
        if not isinstance(raw_options, list):
            raise ValueError("options must be a list")
        normalized: list[dict[str, str]] = []
        for idx, item in enumerate(raw_options[:4]):
            if isinstance(item, str) and item.strip():
                normalized.append({"id": f"opt_{idx + 1}", "label": item.strip()[:48]})
            elif isinstance(item, dict):
                label = str(item.get("label") or "").strip()[:48]
                if label:
                    opt_id = str(item.get("id") or f"opt_{idx + 1}").strip()[:32]
                    normalized.append({"id": opt_id, "label": label})
        return normalized


def _validate_choice_card(payload: dict) -> Optional[dict]:
    if not isinstance(payload, dict):
        return None
    if payload.get("type", "choice_pills") != "choice_pills":
        return None
    try:
        card = ChoicePillsCard.model_validate(payload)
    except ValidationError:
        return None
    return card.model_dump()


def _longest_marker_prefix_suffix(buffer: str, marker: str) -> int:
    """Length of the longest suffix of `buffer` that is a prefix of `marker`."""
    max_len = min(len(buffer), len(marker) - 1)
    for length in range(max_len, 0, -1):
        if buffer.endswith(marker[:length]):
            return length
    return 0


class StreamCardParser:
    """Strips <<<UI_CARD>>>...<<<END_UI_CARD>>> smoothly across arbitrary token chunk boundaries."""

    def __init__(self):
        self._in_card = False
        self._pending = ""
        self._card_buf = ""
        self.prose_parts: list[str] = []
        self.ui_card: Optional[dict] = None

    def feed(self, chunk: str) -> str:
        """Feed raw streamed text and return only safe prose delta to emit immediately."""
        if not chunk:
            return ""
        if self._in_card:
            self._card_buf += chunk
            return ""

        self._pending += chunk
        start_idx = self._pending.find(CARD_START)
        if start_idx != -1:
            prose = self._pending[:start_idx]
            self._card_buf = self._pending[start_idx + len(CARD_START) :]
            self._pending = ""
            self._in_card = True
            if prose:
                self.prose_parts.append(prose)
            return prose

        keep = _longest_marker_prefix_suffix(self._pending, CARD_START)
        if keep:
            emit = self._pending[:-keep]
            self._pending = self._pending[-keep:]
        else:
            emit = self._pending
            self._pending = ""
        if emit:
            self.prose_parts.append(emit)
        return emit

    def finalize(self) -> tuple[str, Optional[dict]]:
        """Flush any trailing buffered prose and parse the optional UI card."""
        trailing = ""
        if not self._in_card and self._pending:
            trailing = self._pending
            self._pending = ""
            self.prose_parts.append(trailing)
        elif self._in_card and self._card_buf:
            raw_card = self._card_buf
            end_idx = raw_card.find(CARD_END)
            if end_idx != -1:
                raw_card = raw_card[:end_idx]
            raw_card = raw_card.strip()
            raw_card = re.sub(r"^```(?:json)?\s*", "", raw_card)
            raw_card = re.sub(r"\s*```$", "", raw_card)
            try:
                parsed = json.loads(raw_card)
                self.ui_card = _validate_choice_card(parsed)
            except (ValueError, TypeError):
                self.ui_card = None

        return trailing, self.ui_card

    @property
    def full_prose(self) -> str:
        return "".join(self.prose_parts).strip()
