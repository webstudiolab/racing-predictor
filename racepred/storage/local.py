from __future__ import annotations

import os
from pathlib import Path

from racepred.storage.base import Storage


class LocalStorage(Storage):
    def __init__(self, root: str | Path = "./data") -> None:
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, key: str) -> Path:
        p = (self.root / key).resolve()
        if self.root not in p.parents and p != self.root:
            raise ValueError(f"Key escapes storage root: {key}")
        return p

    def read_bytes(self, key: str) -> bytes:
        return self._path(key).read_bytes()

    def write_bytes(self, key: str, data: bytes) -> None:
        p = self._path(key)
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_name(p.name + ".tmp")
        tmp.write_bytes(data)
        os.replace(tmp, p)

    def exists(self, key: str) -> bool:
        return self._path(key).is_file()

    def list(self, prefix: str = "") -> list[str]:
        base = self.root
        out = []
        for dirpath, _, files in os.walk(base):
            for f in files:
                if f.endswith(".tmp"):
                    continue
                rel = Path(dirpath, f).relative_to(base).as_posix()
                if rel.startswith(prefix):
                    out.append(rel)
        return sorted(out)

    def delete(self, key: str) -> None:
        p = self._path(key)
        if p.exists():
            p.unlink()

    def size_bytes(self, prefix: str = "") -> int:
        return sum(self._path(k).stat().st_size for k in self.list(prefix))
