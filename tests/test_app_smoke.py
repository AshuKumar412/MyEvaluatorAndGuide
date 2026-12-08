"""Streamlit AppTest smoke tests for app entrypoint and all 10 pages."""

from __future__ import annotations

from pathlib import Path

from streamlit.testing.v1 import AppTest

ROOT = Path(__file__).resolve().parent.parent


def test_app_boots_auth_gate() -> None:
    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=15)
    at.run()
    assert not at.exception
    assert len(at.tabs) >= 2


def test_all_pages_smoke_authenticated(tmp_path: Path, monkeypatch) -> None:
    import streamlit as st_lib
    st_lib.cache_resource.clear()
    monkeypatch.setenv("PLACEMENTPRO_DB", str(tmp_path / "smoke.db"))
    import core.storage as storage_mod
    monkeypatch.setattr(storage_mod, "DEFAULT_DB_PATH", str(tmp_path / "smoke.db"))
    from core.auth import register_user
    from core.seed_loader import install_seed_course
    from core.storage import Storage

    st = Storage(tmp_path / "smoke.db")
    _, _, uid = register_user(st, "smoke_user", "1234")
    assert uid is not None
    install_seed_course(st, uid)
    st.close()

    pages_dir = ROOT / "pages"
    for page_file in sorted(pages_dir.glob("*.py")):
        at = AppTest.from_file(str(page_file), default_timeout=20)
        at.session_state["user_id"] = uid
        at.session_state["username"] = "smoke_user"
        at.run()
        assert not at.exception, f"Page {page_file.name} raised: {at.exception}"
