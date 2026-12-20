"""Storage interface. Keys are slash separated paths relative to the bucket root or ./data."""

from __future__ import annotations

import io
import json
from abc import ABC, abstractmethod
from typing import Any

import pandas as pd


class Storage(ABC):
    @abstractmethod
    def read_bytes(self, key: str) -> bytes: ...

    @abstractmethod
    def write_bytes(self, key: str, data: bytes) -> None: ...

    @abstractmethod
    def exists(self, key: str) -> bool: ...

    @abstractmethod
    def list(self, prefix: str = "") -> list[str]:
        """All keys under prefix, sorted."""

    @abstractmethod
    def delete(self, key: str) -> None: ...

    @abstractmethod
    def size_bytes(self, prefix: str = "") -> int: ...

    # Derived helpers -------------------------------------------------------
    def read_parquet(self, key: str) -> pd.DataFrame:
        return pd.read_parquet(io.BytesIO(self.read_bytes(key)))

    def read_parquet_or_empty(self, key: str) -> pd.DataFrame:
        return self.read_parquet(key) if self.exists(key) else pd.DataFrame()

    def write_parquet(self, key: str, df: pd.DataFrame) -> None:
        buf = io.BytesIO()
        df.reset_index(drop=True).to_parquet(buf, index=False, engine="pyarrow")
        self.write_bytes(key, buf.getvalue())

    def upsert_parquet(self, key: str, df: pd.DataFrame, keys: list[str]) -> int:
        """Insert or replace rows on `keys`. New rows win. Output sorted by keys so reruns are identical."""
        old = self.read_parquet(key) if self.exists(key) else pd.DataFrame()
        if len(old) and len(df):
            merged = pd.concat([old, df], ignore_index=True)
        else:
            merged = old if len(old) else df
        merged = merged.drop_duplicates(subset=keys, keep="last")
        merged = merged.sort_values(keys, kind="mergesort").reset_index(drop=True)
        self.write_parquet(key, merged)
        return len(df)

    def read_json(self, key: str, default: Any = None) -> Any:
        if not self.exists(key):
            return default
        return json.loads(self.read_bytes(key).decode("utf-8"))

    def write_json(self, key: str, obj: Any) -> None:
        self.write_bytes(key, json.dumps(obj, indent=2, sort_keys=True, default=str).encode("utf-8"))

    def read_parquets(self, prefix: str, suffix: str = ".parquet") -> pd.DataFrame:
        frames = [self.read_parquet(k) for k in self.list(prefix) if k.endswith(suffix)]
        frames = [f for f in frames if len(f)]
        return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()
