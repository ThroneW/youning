"""Incremental stream parser that separates natural prose from optional <<<UI_CARD>>> JSON."""
import json
import re
from typing import Optional


CARD_START = "<<<UI_CARD>>>"
CARD_END = "<<<END_UI_CARD>>>"


def _validate_choice_card(payload: dict) -> Optional[dict]:
    if not isinstance(payload, dict):
        return None
    card_type = payload.get("type", "choice_pills")
    if card_type != "choice_pills":
        return None
    prompt = str(payload.get("prompt") or "").strip()[:120]
    raw_options = payload.get("options")
    if not isinstance(raw_options, list):
        return None
    options = []
    for idx, item in enumerate(raw_options[:4]):
        if isinstance(item, str) and item.strip():
            options.append({"id": f"opt_{idx + 1}", "label": item.strip()[:48]})
        elif isinstance(item, dict):
            label = str(item.get("label") or "").strip()[:48]
            if label:
                opt_id = str(item.get("id") or f"opt_{idx + 1}").strip()[:32]
                options.append({"id": opt_id, "label": label})
    if len(options) < 2:
        return None
    return {
        "type": "choice_pills",
        "prompt": prompt,
        "allow_free_text": True,
        "options": options,
    }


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
