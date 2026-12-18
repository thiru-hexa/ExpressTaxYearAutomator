import json
import uuid

from app.core.config import settings
from app.models.schemas import ChangeRecord, RunCreate, RunOption, RunStatus
from app.services.playbooks import load_playbook
from app.services.registry import lookup_commits


class InputError(ValueError):
    """Missing or mismatched inputs: the run stops and asks the user (never guess)."""


OPTIONS_INFO = {
    RunOption.SCHEMA_RULES: ("Schema and business rule changes: new version of the current tax year",
                             ["form", "tax_year", "schema_zip_name", "schema_version", "project_location"], "form_prior_year"),
    RunOption.PREFILE: ("Prefile changes for the upcoming tax year",
                        ["form", "tax_year", "reference_commit_id", "schema_zip_name", "schema_version", "project_location"], "user"),
    RunOption.TAX_YEAR: ("Tax year change", ["form", "tax_year", "project_location"], "registry"),
}
CHANGE_TYPE = {RunOption.SCHEMA_RULES: "schema", RunOption.PREFILE: "prefile", RunOption.TAX_YEAR: "tax_year"}


def _records_dir():
    d = settings.data_dir / "runs"
    d.mkdir(parents=True, exist_ok=True)
    return d


def create_run(req: RunCreate) -> ChangeRecord:
    missing = [f for f in OPTIONS_INFO[req.option][1] if getattr(req, f, None) in (None, "")]
    if missing:
        raise InputError(f"Missing inputs for option {req.option.value}: {', '.join(missing)}")
    if req.option == RunOption.TAX_YEAR and req.reference_commit_id:
        raise InputError("Option 3 pulls commits from the registry; do not supply a commit ID")

    if req.option == RunOption.PREFILE:
        commits = [req.reference_commit_id]
    elif req.option == RunOption.TAX_YEAR:
        commits = lookup_commits(req.form.value, "tax_year", req.tax_year)
        if not commits:
            raise InputError(f"No registry commits mapped for {req.form.value} tax year {req.tax_year}")
    else:
        commits = lookup_commits(req.form.value, "schema", (req.tax_year or 0) - 1) if req.tax_year else []

    playbook = load_playbook(req.option)
    record = ChangeRecord(
        id=uuid.uuid4().hex[:12],
        option=req.option,
        form=req.form,
        tax_year=req.tax_year,
        reference_commit_ids=commits,
        schema_zip_name=req.schema_zip_name,
        schema_version=req.schema_version,
        project_location=req.project_location,
        playbook=playbook["name"],
        status=RunStatus.READY,
    )
    (_records_dir() / f"{record.id}.json").write_text(record.model_dump_json(indent=2), encoding="utf-8")
    return record


def list_runs() -> list[ChangeRecord]:
    return [ChangeRecord(**json.loads(p.read_text(encoding="utf-8"))) for p in sorted(_records_dir().glob("*.json"))]


def get_run(run_id: str) -> ChangeRecord | None:
    p = _records_dir() / f"{run_id}.json"
    return ChangeRecord(**json.loads(p.read_text(encoding="utf-8"))) if p.exists() else None


def save_run(rec: ChangeRecord) -> None:
    (_records_dir() / f"{rec.id}.json").write_text(rec.model_dump_json(indent=2), encoding="utf-8")


def save_upload(name: str, data: bytes) -> str:
    from pathlib import Path
    safe = Path(name).name
    d = settings.data_dir / "uploads"
    d.mkdir(parents=True, exist_ok=True)
    (d / safe).write_bytes(data)
    return safe
