"""Incremental stream parser that separates natural prose from optional <<<UI_CARD>>> JSON."""
import json
import re
from typing import Any, Literal, Optional
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator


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


class ReflectionCard(BaseModel):
    """Warm journal card separating objective facts, amplified worries, core needs & gentle reframe."""

    model_config = ConfigDict(extra="ignore")

    type: Literal["reflection_card"] = "reflection_card"
    title: str = "情绪梳理小卡"
    facts: str = Field(min_length=2)
    amplified_worry: str = Field(min_length=2)
    underlying_need: str = Field(min_length=2)
    gentle_reframe: str = Field(min_length=2)
    memory_summary: str = ""

    @field_validator("title", mode="before")
    @classmethod
    def _clean_title(cls, value: Any) -> str:
        cleaned = str(value or "").strip()[:40]
        return cleaned or "情绪梳理小卡"

    @field_validator("facts", "amplified_worry", "underlying_need", mode="before")
    @classmethod
    def _clean_short_field(cls, value: Any) -> str:
        return str(value or "").strip()[:140]

    @field_validator("gentle_reframe", mode="before")
    @classmethod
    def _clean_reframe(cls, value: Any) -> str:
        return str(value or "").strip()[:160]

    @field_validator("memory_summary", mode="before")
    @classmethod
    def _clean_summary(cls, value: Any) -> str:
        return str(value or "").strip()[:220]

    @model_validator(mode="after")
    def _ensure_memory_summary(self) -> "ReflectionCard":
        if not self.memory_summary:
            self.memory_summary = f"情绪梳理：{self.facts}；新视角：{self.gentle_reframe}"[:220]
        return self


class DecisionOptionItem(BaseModel):
    model_config = ConfigDict(extra="ignore")

    name: str = Field(min_length=1)
    pros: str = Field(min_length=1)
    concern: str = Field(min_length=1)

    @field_validator("name", mode="before")
    @classmethod
    def _clean_name(cls, value: Any) -> str:
        return str(value or "").strip()[:40]

    @field_validator("pros", "concern", mode="before")
    @classmethod
    def _clean_detail(cls, value: Any) -> str:
        return str(value or "").strip()[:100]


class DecisionCard(BaseModel):
    """Warm journal card clarifying a dilemma, core values, 2-3 options, and a low-cost micro-experiment."""

    model_config = ConfigDict(extra="ignore")

    type: Literal["decision_card"] = "decision_card"
    title: str = "抉择思考小卡"
    dilemma: str = Field(min_length=2)
    core_values: list[str] = Field(default_factory=list, max_length=4)
    options: list[DecisionOptionItem] = Field(min_length=2, max_length=3)
    min_experiment: str = Field(min_length=2)
    memory_summary: str = ""

    @field_validator("title", mode="before")
    @classmethod
    def _clean_title(cls, value: Any) -> str:
        cleaned = str(value or "").strip()[:40]
        return cleaned or "抉择思考小卡"

    @field_validator("dilemma", mode="before")
    @classmethod
    def _clean_dilemma(cls, value: Any) -> str:
        return str(value or "").strip()[:120]

    @field_validator("core_values", mode="before")
    @classmethod
    def _clean_values(cls, raw: Any) -> list[str]:
        if not isinstance(raw, list):
            return []
        return [str(v or "").strip()[:24] for v in raw[:4] if str(v or "").strip()]

    @field_validator("options", mode="before")
    @classmethod
    def _cap_options(cls, raw: Any) -> Any:
        if isinstance(raw, list):
            return raw[:3]
        return raw

    @field_validator("min_experiment", mode="before")
    @classmethod
    def _clean_experiment(cls, value: Any) -> str:
        return str(value or "").strip()[:160]

    @field_validator("memory_summary", mode="before")
    @classmethod
    def _clean_summary(cls, value: Any) -> str:
        return str(value or "").strip()[:220]

    @model_validator(mode="after")
    def _ensure_memory_summary(self) -> "DecisionCard":
        if not self.memory_summary:
            self.memory_summary = f"抉择思考：{self.dilemma}；本周最小实验：{self.min_experiment}"[:220]
        return self


CARD_MODELS = {
    "choice_pills": ChoicePillsCard,
    "reflection_card": ReflectionCard,
    "decision_card": DecisionCard,
}


def _validate_ui_card(payload: dict) -> Optional[dict]:
    if not isinstance(payload, dict):
        return None
    card_type = payload.get("type", "choice_pills")
    model_cls = CARD_MODELS.get(card_type)
    if model_cls is None:
        return None
    try:
        card = model_cls.model_validate(payload)
    except ValidationError:
        return None
    return card.model_dump()


# Backward-compatible alias
_validate_choice_card = _validate_ui_card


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
                self.ui_card = _validate_ui_card(parsed)
            except (ValueError, TypeError):
                self.ui_card = None

        return trailing, self.ui_card

    @property
    def full_prose(self) -> str:
        return "".join(self.prose_parts).strip()
