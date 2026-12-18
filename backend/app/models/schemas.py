from datetime import datetime, timezone
from enum import Enum

from pydantic import BaseModel, Field


class Form(str, Enum):
    F2290 = "2290"
    F8849 = "8849"
    F2290A = "2290A"


class RunOption(int, Enum):
    SCHEMA_RULES = 1
    PREFILE = 2
    TAX_YEAR = 3


class RunStatus(str, Enum):
    AWAITING_INPUT = "awaiting_input"
    READY = "ready"
    RUNNING = "running"
    IN_REVIEW = "in_review"
    STOPPED = "stopped"  # a step could not be done as written, needs a developer
    FAILED = "failed"


class OptionInfo(BaseModel):
    option: RunOption
    title: str
    required_inputs: list[str]
    commit_source: str  # "registry" | "user" | "form_prior_year"


class RunCreate(BaseModel):
    option: RunOption
    form: Form
    tax_year: int | None = Field(default=None, ge=2000, le=2100)
    reference_commit_id: str | None = Field(default=None, pattern=r"^[0-9a-fA-F]{7,40}$")
    schema_zip_name: str | None = None
    schema_version: str | None = Field(default=None, pattern=r"^[Vv]?\d+(?:[._]\d+)*$")
    project_location: str | None = None


class StepStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    DONE = "done"
    SKIPPED = "skipped"
    STOPPED = "stopped"
    FAILED = "failed"


class StepResult(BaseModel):
    id: str
    title: str
    status: StepStatus = StepStatus.PENDING
    changed_files: list[str] = []
    commit: str | None = None
    build_ok: bool | None = None
    output: str = ""


class CheckResult(BaseModel):
    command: str
    ok: bool
    output: str = ""


class ChangeRecord(BaseModel):
    id: str
    option: RunOption
    form: Form
    tax_year: int | None
    reference_commit_ids: list[str]
    schema_zip_name: str | None
    schema_version: str | None = None
    project_location: str | None = None
    playbook: str
    status: RunStatus
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    notes: list[str] = []
    branch: str | None = None
    base_branch: str | None = None
    pr_url: str | None = None
    executor: str | None = None
    steps: list[StepResult] = []
    checks: list[CheckResult] = []
    human_steps: list[str] = []
    pr_description_file: str | None = None
