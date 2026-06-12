"""Pane-text heuristics.

Pure functions over captured pane output. These encode the dispatcher pitfalls
once so callers stop relearning them. Match strings drift as the worker TUI
changes, so keep them in this constants block. Updating is a one-file change.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

# ── PANE PATTERN CONSTANTS (update here when the TUI shifts) ──────────────
#
# Idle: pane ends at a bare prompt indicator with no active tool call.
# Suggested-prompt: a recommended follow-up sitting in the input box without
#   ever being sent. The text-pattern looks like the input-box marker.
# Injection-dialog: a verify/confirm picker requiring the operator to choose
#   option 1, 2, 3.
# Compact-then-idle: a conversation-compacted notice followed by an idle prompt
#   with no tool calls. That is the swallowed-dispatch signature.

PROMPT_INDICATORS = ("❯", "❯", ">")  # input prompt glyph variants
INPUT_BOX_MARKERS = ("│ ❯", "│ ❯", "│ >", "│  ❯")
SUGGEST_HINTS = (
    "suggested",
    "press enter to send",
    "tab to accept",
    "press tab to accept",
)
INJECTION_DIALOG_MARKERS = (
    "verify task",
    "confirm task",
    "choose an option",
    "do you want to proceed",
    "❯ 1.",
    "1. yes",
    "2. yes, and",
    "3. no",
    "do you trust the files in this folder",
)
COMPACT_MARKERS = (
    "conversation compacted",
    "✻ conversation compacted",
    "compacted the conversation",
    "context summary written",
)
TOOL_CALL_MARKERS = (
    "● running",
    "● tool",
    "running tool",
    "esc to interrupt",
    "interrupt",
)


@dataclass
class Classification:
    state: str
    flags: list[str] = field(default_factory=list)
    hint: str | None = None


def _lower_tail(text: str, n: int = 60) -> str:
    lines = text.splitlines()
    tail = "\n".join(lines[-n:]) if lines else text
    return tail.lower()


def _has_any(text: str, needles: tuple[str, ...]) -> bool:
    return any(n in text for n in needles)


_BOX_BORDER_CHARS = set("╭╮╰╯─│ \t")


def _is_box_border(line: str) -> bool:
    stripped = line.strip()
    if not stripped:
        return False
    return all(ch in _BOX_BORDER_CHARS for ch in stripped)


def _line_looks_like_input(line: str) -> bool:
    stripped = line.strip()
    if not stripped:
        return False
    return any(marker in line for marker in INPUT_BOX_MARKERS) or stripped.startswith(
        PROMPT_INDICATORS
    )


def _input_line_payload(text: str) -> str | None:
    """Return the trimmed payload of the input-box line near the bottom, if any.

    We skip past trailing box borders (╰─╯) so the heuristic finds the input
    line even when the bottom of the pane is the closing border of the box.
    """
    lines = [line for line in text.splitlines() if line.strip()]
    for line in reversed(lines):
        if _is_box_border(line):
            continue
        if _line_looks_like_input(line):
            stripped = line.strip()
            # Strip the closing box edge if present.
            if stripped.endswith("│"):
                stripped = stripped[:-1].rstrip()
            for marker in INPUT_BOX_MARKERS + PROMPT_INDICATORS:
                if stripped.startswith(marker):
                    stripped = stripped[len(marker) :].strip()
                    break
                if marker in stripped:
                    stripped = stripped.split(marker, 1)[1].strip()
                    break
            return stripped
        # First substantive non-input line: stop. The input box is gone.
        return None
    return None


_COMPACT_LINE_RE = re.compile(r"conversation compacted", re.IGNORECASE)


def classify_pane(text: str) -> Classification:
    if not text or not text.strip():
        return Classification(state="empty")

    lowered = _lower_tail(text)
    flags: list[str] = []
    hint: str | None = None

    in_tool_call = _has_any(lowered, TOOL_CALL_MARKERS)
    has_input_indicator = any(marker in text for marker in INPUT_BOX_MARKERS) or any(
        line.lstrip().startswith(PROMPT_INDICATORS) for line in text.splitlines()
    )

    if _has_any(lowered, INJECTION_DIALOG_MARKERS):
        flags.append("injection_dialog")
        hint = "respond via reply tool with the option number (often '1')"

    payload = _input_line_payload(text)
    if payload:
        # If the bottom of the input box has text the worker hasn't sent, treat
        # it as a suggested prompt unless we can see the worker is mid-tool.
        if not in_tool_call and (
            _has_any(lowered, SUGGEST_HINTS) or _looks_like_unsent_input(payload)
        ):
            flags.append("suggested_prompt")
            if hint is None:
                hint = "suggested prompt is sitting in the input box, never sent"

    if _COMPACT_LINE_RE.search(text):
        if not in_tool_call and has_input_indicator:
            flags.append("compact_then_idle")
            if hint is None:
                hint = (
                    "conversation compacted then went idle. The last dispatch may have "
                    "been swallowed. anti_compact_resend will retry once."
                )

    if in_tool_call:
        state = "working"
    elif "injection_dialog" in flags:
        state = "awaiting_choice"
    elif has_input_indicator:
        state = "idle_at_prompt"
        flags.append("idle_at_prompt")
    else:
        state = "unknown"

    return Classification(state=state, flags=flags, hint=hint)


def _looks_like_unsent_input(payload: str) -> bool:
    # Heuristic: short imperative-looking text in the input box is almost
    # always a suggested follow-up the worker drafted but did not send. Long
    # text usually means the operator is actively typing.
    if len(payload) > 240:
        return False
    if payload.endswith(("?", ".", "!")):
        return True
    if payload.lower().startswith(("could you", "would you", "should i", "let me", "i'll", "try ")):
        return True
    return False
