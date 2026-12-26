"""Object storage abstraction. Local filesystem implementation (S3/R2 can implement the same API)."""
from __future__ import annotations

import os
import shutil
from pathlib import Path

from .config import get_settings


class LocalStorage:
    def __init__(self, root: Path):
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def path(self, key: str) -> Path:
        root_str = os.path.abspath(str(self.root))
        candidate = os.path.abspath(os.path.join(root_str, key))
        norm_root = os.path.normcase(root_str)
        norm_cand = os.path.normcase(candidate)
        if norm_cand != norm_root and not norm_cand.startswith(norm_root + os.sep):
            raise ValueError("invalid storage key")
        return Path(candidate)

    def put_bytes(self, key: str, data: bytes) -> str:
        p = self.path(key)
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(p.suffix + ".tmp")
        tmp.write_bytes(data)
        os.replace(tmp, p)
        return key

    def put_file(self, key: str, src: Path, move: bool = False) -> str:
        p = self.path(key)
        p.parent.mkdir(parents=True, exist_ok=True)
        if move:
            shutil.move(str(src), p)
        else:
            shutil.copyfile(src, p)
        return key

    def get_bytes(self, key: str) -> bytes:
        return self.path(key).read_bytes()

    def exists(self, key: str | None) -> bool:
        return bool(key) and self.path(key).exists()

    def size(self, key: str) -> int:
        return self.path(key).stat().st_size

    def delete(self, key: str) -> None:
        p = self.path(key)
        if p.is_file():
            p.unlink(missing_ok=True)

    def delete_prefix(self, prefix: str) -> None:
        p = self.path(prefix)
        if p.is_dir():
            shutil.rmtree(p, ignore_errors=True)


_storage: LocalStorage | None = None


def get_storage() -> LocalStorage:
    global _storage
    if _storage is None:
        _storage = LocalStorage(get_settings().storage_dir)
    return _storage


# ---- Key layout helpers ----
def upload_dir(upload_id: str) -> str:
    return f"uploads/{upload_id}"


def doc_prefix(doc_id: str) -> str:
    return f"docs/{doc_id}"


def source_key(doc_id: str) -> str:
    return f"docs/{doc_id}/source.pdf"


def page_key(doc_id: str, page_id: str, name: str) -> str:
    return f"docs/{doc_id}/pages/{page_id}/{name}"


def output_key(doc_id: str, name: str) -> str:
    return f"docs/{doc_id}/output/{name}"
