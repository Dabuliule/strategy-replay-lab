from __future__ import annotations

from pathlib import Path

import pandas as pd


class ParquetCache:
    def __init__(self, root: str | Path = "data/cache/akshare") -> None:
        self.root = Path(root)

    def read(self, key: str | Path) -> pd.DataFrame | None:
        path = self.root / key
        if not path.exists():
            return None
        return pd.read_parquet(path)

    def write(self, key: str | Path, frame: pd.DataFrame) -> Path:
        path = self.root / key
        path.parent.mkdir(parents=True, exist_ok=True)
        frame.to_parquet(path, index=False)
        return path
