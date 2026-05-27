from __future__ import annotations

import os
import threading

from main_wave_selector.data.provider import _proxy_env


def test_proxy_env_is_safe_for_overlapping_no_proxy_contexts(monkeypatch):
    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:8080")
    entered = threading.Event()
    release = threading.Event()

    def hold_context() -> None:
        with _proxy_env(use_env_proxy=False):
            entered.set()
            release.wait(timeout=5)

    worker = threading.Thread(target=hold_context)
    worker.start()
    assert entered.wait(timeout=5)

    with _proxy_env(use_env_proxy=False):
        assert "HTTP_PROXY" not in os.environ
        assert os.environ["NO_PROXY"] == "*"

    assert "HTTP_PROXY" not in os.environ
    release.set()
    worker.join(timeout=5)

    assert os.environ["HTTP_PROXY"] == "http://127.0.0.1:8080"
