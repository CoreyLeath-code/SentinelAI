"""Regression tests for the standalone inference dashboard's HTTP boundary."""
import runpy
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import httpx
import pytest

APP = Path(__file__).resolve().parents[1] / "dashboard" / "app.py"


@pytest.fixture
def dashboard(monkeypatch):
    st = MagicMock()
    st.button.return_value = True
    st.text_area.return_value = "http://untrusted.invalid/private"
    monkeypatch.setitem(sys.modules, "streamlit", st)
    monkeypatch.setenv("API_BEARER_TOKEN", "test-only-token")
    with patch("httpx.Client") as client:
        session = client.return_value.__enter__.return_value
        session.post.return_value = httpx.Response(
            200,
            json={"response": "ok"},
            request=httpx.Request("POST", "http://127.0.0.1:8000/infer"),
        )
        yield st, client, session


def test_prompt_cannot_select_request_destination(dashboard):
    st, client, session = dashboard
    runpy.run_path(str(APP))
    st.text_input.assert_not_called()
    client.assert_called_once_with(
        timeout=30.0, follow_redirects=False, trust_env=False
    )
    session.post.assert_called_once_with(
        "http://127.0.0.1:8000/infer",
        json={"prompt": "http://untrusted.invalid/private"},
        headers={"Authorization": "Bearer test-only-token"},
    )
    st.success.assert_called_once_with("Inference Complete")
    st.write.assert_called_once_with("ok")


def test_missing_token_prevents_request(dashboard, monkeypatch):
    st, client, _ = dashboard
    monkeypatch.delenv("API_BEARER_TOKEN")
    runpy.run_path(str(APP))
    client.assert_not_called()
    st.error.assert_called_once()


def test_redirect_is_rejected(dashboard):
    st, _, session = dashboard
    session.post.return_value = httpx.Response(
        307,
        headers={"Location": "http://untrusted.invalid/private"},
        request=httpx.Request("POST", "http://127.0.0.1:8000/infer"),
    )
    runpy.run_path(str(APP))
    session.post.assert_called_once()
    st.error.assert_called_once_with("Inference failed")
    st.success.assert_not_called()


def test_timeout_is_handled(dashboard):
    st, _, session = dashboard
    session.post.side_effect = httpx.ReadTimeout("test timeout")
    runpy.run_path(str(APP))
    st.error.assert_called_once_with("Inference failed")
    st.success.assert_not_called()


def test_invalid_response_is_handled(dashboard):
    st, _, session = dashboard
    session.post.return_value = httpx.Response(
        200,
        json={"unexpected": "value"},
        request=httpx.Request("POST", "http://127.0.0.1:8000/infer"),
    )
    runpy.run_path(str(APP))
    st.error.assert_called_once_with("Inference failed")
    st.success.assert_not_called()


def test_blank_prompt_prevents_request(dashboard):
    st, client, _ = dashboard
    st.text_area.return_value = "   "
    runpy.run_path(str(APP))
    client.assert_not_called()
    st.error.assert_called_once()
