"""Deterministic build step run around the agents (never by an agent)."""
import shutil
import subprocess
from pathlib import Path

from app.core.config import settings

VSWHERE = r"C:\Program Files (x86)\Microsoft Visual Studio\Installer\vswhere.exe"


class BuildToolError(RuntimeError):
    pass


def find_msbuild() -> str:
    if settings.msbuild_path:
        return settings.msbuild_path
    on_path = shutil.which("msbuild")
    if on_path:
        return on_path
    if Path(VSWHERE).exists():
        p = subprocess.run([VSWHERE, "-latest", "-products", "*", "-requires", "Microsoft.Component.MSBuild",
                            "-find", r"MSBuild\**\Bin\MSBuild.exe"], capture_output=True, text=True)
        first = (p.stdout or "").strip().splitlines()
        if first:
            return first[0].strip()
    raise BuildToolError("MSBuild not found; set ETT_MSBUILD_PATH")


def build(repo: Path, target: str) -> tuple[bool, str]:
    """Restore and build `target` (a .csproj or .sln path relative to the repo). Returns (ok, tail of output)."""
    cmd = [find_msbuild(), target, "/restore", "/t:Build", "/p:Configuration=Debug", "/m", "/nologo", "/v:minimal"]
    try:
        p = subprocess.run(cmd, cwd=repo, capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=settings.build_timeout_seconds)
    except subprocess.TimeoutExpired:
        return False, "Build timed out"
    out = (p.stdout or "") + (p.stderr or "")
    errors = [l for l in out.splitlines() if ": error " in l]
    return p.returncode == 0, ("\n".join(errors[:40]) if errors else out)[-4000:]
