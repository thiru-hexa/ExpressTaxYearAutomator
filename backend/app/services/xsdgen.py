"""Generate the raw C# schema class with xsd.exe. Run by the orchestrator, never by an agent
(xsd.exe lives in the Windows SDK, outside the agent's permitted folders)."""
import shutil
import subprocess
from pathlib import Path

from app.core.config import settings


class XsdError(RuntimeError):
    pass


def find_xsd() -> str:
    if settings.xsd_path:
        return settings.xsd_path
    on_path = shutil.which("xsd")
    if on_path:
        return on_path
    base = Path(r"C:\Program Files (x86)\Microsoft SDKs\Windows")
    candidates = sorted(base.glob(r"v*\bin\NETFX * Tools\xsd.exe"), reverse=True) if base.exists() else []
    if candidates:
        return str(candidates[0])
    raise XsdError("xsd.exe not found; install the .NET Framework SDK or set ETT_XSD_PATH")


def generate(schema_dir: Path, form: str, out_dir: Path) -> Path:
    """xsd /c Return{form}.xsd -> out_dir/Return{form}.cs"""
    xsds = sorted(schema_dir.rglob(f"Return{form}.xsd"))
    if not xsds:
        raise XsdError(f"Return{form}.xsd not found in the unpacked ZIP; is this the {form} schema?")
    out_dir.mkdir(parents=True, exist_ok=True)
    p = subprocess.run([find_xsd(), xsds[0].name, "/c", f"/o:{out_dir}"], cwd=xsds[0].parent,
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300)
    cs = out_dir / f"Return{form}.cs"
    if p.returncode != 0 or not cs.exists():
        raise XsdError(f"xsd.exe failed: {((p.stdout or '') + (p.stderr or ''))[-800:]}")
    return cs
