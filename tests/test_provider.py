from __future__ import annotations

import os
import threading

from main_wave_selector.data.provider import _akshare_progress, _proxy_env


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


def test_akshare_progress_is_disabled_and_restored():
    import akshare as ak

    globals_ = ak.stock_zh_a_hist_tx.__globals__
    original = globals_["get_tqdm"]

    with _akshare_progress(enabled=False):
        patched = globals_["get_tqdm"]
        assert patched is not original
        assert list(patched()(range(3), leave=False)) == [0, 1, 2]

    assert globals_["get_tqdm"] is original


def test_akshare_progress_nested_context_restores_once():
    import akshare as ak

    globals_ = ak.stock_zh_a_hist_tx.__globals__
    original = globals_["get_tqdm"]

    with _akshare_progress(enabled=False):
        patched = globals_["get_tqdm"]
        with _akshare_progress(enabled=False):
            assert globals_["get_tqdm"] is patched
        assert globals_["get_tqdm"] is patched

    assert globals_["get_tqdm"] is original
