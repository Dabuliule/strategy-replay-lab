from __future__ import annotations

import os
from collections.abc import Iterator
from contextlib import contextmanager

import pandas as pd


class AkShareProvider:
    def __init__(self, use_env_proxy: bool = True) -> None:
        self.use_env_proxy = use_env_proxy

    def get_a_share_spot(self) -> pd.DataFrame:
        import akshare as ak

        with _proxy_env(self.use_env_proxy):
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
        with _proxy_env(self.use_env_proxy):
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
def _proxy_env(use_env_proxy: bool) -> Iterator[None]:
    if use_env_proxy:
        yield
        return

    proxy_keys = [
        "HTTP_PROXY",
        "HTTPS_PROXY",
        "ALL_PROXY",
        "NO_PROXY",
        "http_proxy",
        "https_proxy",
        "all_proxy",
        "no_proxy",
    ]
    original = {key: os.environ.get(key) for key in proxy_keys}
    try:
        for key in proxy_keys:
            os.environ.pop(key, None)
        os.environ["NO_PROXY"] = "*"
        os.environ["no_proxy"] = "*"
        yield
    finally:
        for key in proxy_keys:
            if original[key] is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = original[key]


def normalize_symbol(symbol: str) -> str:
    return str(symbol).strip().zfill(6)[-6:]


def _tx_symbol(symbol: str) -> str:
    code = normalize_symbol(symbol)
    if code.startswith(("5", "6", "9")):
        return f"sh{code}"
    if code.startswith(("4", "8")):
        return f"bj{code}"
    return f"sz{code}"
