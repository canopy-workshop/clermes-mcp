"""Pane classification tests."""

from __future__ import annotations

from clermes_mcp.pane import classify_pane

IDLE_TEXT = """\
Output of last tool call:
done
╭────────────────────────────╮
│ ❯                          │
╰────────────────────────────╯
"""

SUGGESTED_PROMPT_TEXT = """\
Output of last tool call.
╭───────────────────────────────────────╮
│ ❯ Try running the tests for this fix? │
╰───────────────────────────────────────╯
"""

INJECTION_DIALOG_TEXT = """\
Verify task
Do you want to proceed with this action?
❯ 1. Yes
  2. Yes, and don't ask again
  3. No, tell Claude what to do differently
"""

COMPACT_IDLE_TEXT = """\
✻ Conversation compacted. Context summary written.
╭────────────────────────────╮
│ ❯                          │
╰────────────────────────────╯
"""

WORKING_TEXT = """\
● Running Bash(grep -r foo /src)
  ⎿  esc to interrupt
"""

TRUST_DIALOG_TEXT = """\
Do you trust the files in this folder?
❯ 1. Yes, I trust this folder
  2. No
"""


def test_empty_text_is_empty():
    assert classify_pane("").state == "empty"


def test_idle_at_prompt():
    c = classify_pane(IDLE_TEXT)
    assert c.state == "idle_at_prompt"
    assert "idle_at_prompt" in c.flags


def test_suggested_prompt_flag():
    c = classify_pane(SUGGESTED_PROMPT_TEXT)
    assert "suggested_prompt" in c.flags


def test_injection_dialog_flag():
    c = classify_pane(INJECTION_DIALOG_TEXT)
    assert "injection_dialog" in c.flags
    assert c.state == "awaiting_choice"
    assert c.hint and "reply" in c.hint


def test_trust_dialog_is_injection():
    c = classify_pane(TRUST_DIALOG_TEXT)
    assert "injection_dialog" in c.flags


def test_compact_then_idle_flag():
    c = classify_pane(COMPACT_IDLE_TEXT)
    assert "compact_then_idle" in c.flags
    assert c.hint and "swallowed" in c.hint


def test_working_state_no_idle_flags():
    c = classify_pane(WORKING_TEXT)
    assert c.state == "working"
    assert "idle_at_prompt" not in c.flags
    assert "suggested_prompt" not in c.flags
