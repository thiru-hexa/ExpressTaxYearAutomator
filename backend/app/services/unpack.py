"""Deterministic unpacking of the IRS schema / business rule ZIP (done by the orchestrator, not an agent).

The IRS ships a ZIP that itself holds ZIPs (schema and business rules), so nested archives are
extracted into a folder named after each one. Extraction goes to a folder OUTSIDE the repo, which
the agent is then given read access to.
"""
import shutil
import zipfile
from pathlib import Path

MAX_TOTAL_BYTES = 500 * 1024 * 1024
MAX_DEPTH = 3


class UnpackError(ValueError):
    pass


def _safe_extract(zf: zipfile.ZipFile, dest: Path) -> int:
    total = 0
    root = dest.resolve()
    for info in zf.infolist():
        target = (dest / info.filename).resolve()
        if root != target and root not in target.parents:
            raise UnpackError(f"Unsafe path in ZIP: {info.filename}")
        total += info.file_size
    if total > MAX_TOTAL_BYTES:
        raise UnpackError("ZIP is too large to unpack")
    zf.extractall(dest)
    return total


def unpack(zip_path: Path, dest: Path, depth: int = 0) -> Path:
    if not zip_path.exists():
        raise UnpackError(f"Schema ZIP not found: {zip_path}")
    if depth == 0 and dest.exists():
        shutil.rmtree(dest)
    dest.mkdir(parents=True, exist_ok=True)
    try:
        with zipfile.ZipFile(zip_path) as zf:
            _safe_extract(zf, dest)
    except zipfile.BadZipFile:
        raise UnpackError(f"Not a valid ZIP file: {zip_path.name}") from None
    if depth < MAX_DEPTH:
        for inner in sorted(dest.rglob("*.zip")):
            if inner.is_file():
                unpack(inner, inner.with_suffix(""), depth + 1)
                inner.unlink()
    return dest


def listing(root: Path, limit: int = 60) -> list[str]:
    files = sorted(p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file())
    return files[:limit] + ([f"... and {len(files) - limit} more"] if len(files) > limit else [])
