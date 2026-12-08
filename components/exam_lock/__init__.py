"""Bidirectional Streamlit custom component for browser-based exam focus lock."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import streamlit.components.v1 as components

_COMPONENT_DIR = Path(__file__).resolve().parent
_exam_lock_component = components.declare_component("exam_lock", path=str(_COMPONENT_DIR))


def render_exam_lock(
    attempt_id: int,
    lock_level: str,
    remaining_seconds: int,
    violation_count: int,
    key: str = "exam_lock_widget",
) -> dict[str, Any] | None:
    """Render the browser-based focus lock widget and return latest violation event if any."""
    return _exam_lock_component(
        attempt_id=attempt_id,
        lock_level=lock_level,
        remaining_seconds=remaining_seconds,
        violation_count=violation_count,
        default=None,
        key=key,
    )
