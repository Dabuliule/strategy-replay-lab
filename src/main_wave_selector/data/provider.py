from __future__ import annotations

import os
import threading
from collections.abc import Iterator
from contextlib import contextmanager

import pandas as pd

_PROXY_KEYS = [
    "HTTP_PROXY",
    "HTTPS_PROXY",
    "ALL_PROXY",
    "NO_PROXY",
    "http_proxy",
    "https_proxy",
    "all_proxy",
    "no_proxy",
]
_PROXY_LOCK = threading.RLock()
_PROXY_DISABLE_DEPTH = 0
_PROXY_ORIGINAL: dict[str, str | None] | None = None
_AKSHARE_PROGRESS_LOCK = threading.RLock()
_AKSHARE_PROGRESS_DISABLE_DEPTH = 0
_AKSHARE_PROGRESS_ORIGINALS: list[tuple[dict[str, object], object]] = []


class AkShareProvider:
    def __init__(self, use_env_proxy: bool = True, show_progress: bool = False) -> None:
        self.use_env_proxy = use_env_proxy
        self.show_progress = show_progress

    def get_a_share_spot(self) -> pd.DataFrame:
        import akshare as ak

        with _proxy_env(self.use_env_proxy), _akshare_progress(self.show_progress):
            try:
                return ak.stock_zh_a_spot_em()
            except Exception:
                return ak.stock_zh_a_spot()

    def get_daily_bars(
        self,
        symbol: str,
        start_date: str,
        end_date: str,
        adjust: str = "qfq",
    ) -> pd.DataFrame:
        import akshare as ak

        ak_adjust = "" if adjust == "none" else adjust
        with _proxy_env(self.use_env_proxy), _akshare_progress(self.show_progress):
            try:
                return ak.stock_zh_a_hist(
                    symbol=normalize_symbol(symbol),
                    period="daily",
                    start_date=start_date,
                    end_date=end_date,
                    adjust=ak_adjust,
                )
            except Exception:
                return ak.stock_zh_a_hist_tx(
                    symbol=_tx_symbol(symbol),
                    start_date=start_date,
                    end_date=end_date,
                    adjust=ak_adjust,
                )


@contextmanager
def _akshare_progress(enabled: bool) -> Iterator[None]:
    global _AKSHARE_PROGRESS_DISABLE_DEPTH, _AKSHARE_PROGRESS_ORIGINALS

    if enabled:
        yield
        return

    with _AKSHARE_PROGRESS_LOCK:
        if _AKSHARE_PROGRESS_DISABLE_DEPTH == 0:
            _AKSHARE_PROGRESS_ORIGINALS = []
            for globals_ in _akshare_progress_globals():
                original = globals_.get("get_tqdm")
                if original is not None:
                    _AKSHARE_PROGRESS_ORIGINALS.append((globals_, original))
                    globals_["get_tqdm"] = _disabled_tqdm_factory
        _AKSHARE_PROGRESS_DISABLE_DEPTH += 1

    try:
        yield
    finally:
        with _AKSHARE_PROGRESS_LOCK:
            _AKSHARE_PROGRESS_DISABLE_DEPTH -= 1
            if _AKSHARE_PROGRESS_DISABLE_DEPTH == 0:
                for globals_, original in _AKSHARE_PROGRESS_ORIGINALS:
                    globals_["get_tqdm"] = original
                _AKSHARE_PROGRESS_ORIGINALS = []


def _akshare_progress_globals() -> list[dict[str, object]]:
    import akshare as ak

    targets = [
        getattr(ak, "stock_zh_a_hist_tx", None),
    ]
    return [target.__globals__ for target in targets if hasattr(target, "__globals__")]


def _disabled_tqdm_factory(*_args: object, **_kwargs: object):
    return lambda iterable, *args, **kwargs: iterable


@contextmanager
def _proxy_env(use_env_proxy: bool) -> Iterator[None]:
    global _PROXY_DISABLE_DEPTH, _PROXY_ORIGINAL

    if use_env_proxy:
        yield
        return

    with _PROXY_LOCK:
        if _PROXY_DISABLE_DEPTH == 0:
            _PROXY_ORIGINAL = {key: os.environ.get(key) for key in _PROXY_KEYS}
            for key in _PROXY_KEYS:
                os.environ.pop(key, None)
            os.environ["NO_PROXY"] = "*"
            os.environ["no_proxy"] = "*"
        _PROXY_DISABLE_DEPTH += 1

    try:
        yield
    finally:
        with _PROXY_LOCK:
            _PROXY_DISABLE_DEPTH -= 1
            if _PROXY_DISABLE_DEPTH == 0 and _PROXY_ORIGINAL is not None:
                for key in _PROXY_KEYS:
                    if _PROXY_ORIGINAL[key] is None:
                        os.environ.pop(key, None)
                    else:
                        os.environ[key] = _PROXY_ORIGINAL[key]
                _PROXY_ORIGINAL = None


def normalize_symbol(symbol: str) -> str:
    return str(symbol).strip().zfill(6)[-6:]


def _tx_symbol(symbol: str) -> str:
    code = normalize_symbol(symbol)
    if code.startswith(("5", "6", "9")):
        return f"sh{code}"
    if code.startswith(("4", "8")):
        return f"bj{code}"
    return f"sz{code}"
