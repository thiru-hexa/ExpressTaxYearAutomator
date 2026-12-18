from fastapi import APIRouter, BackgroundTasks, File, HTTPException, UploadFile

from app.models.schemas import ChangeRecord, OptionInfo, RunCreate, RunOption
from app.services import orchestrator, runs
from app.services.executors import get_executor
from app.services.placeholders import PlaceholderError
from app.services.playbooks import load_playbook

router = APIRouter(prefix="/api")


@router.get("/health")
def health():
    return {"status": "ok"}


@router.get("/options", response_model=list[OptionInfo])
def options():
    return [
        OptionInfo(option=o, title=t, required_inputs=i, commit_source=c)
        for o, (t, i, c) in runs.OPTIONS_INFO.items()
    ]


@router.get("/playbooks/{option}")
def playbook(option: RunOption):
    return load_playbook(option)


@router.post("/runs", response_model=ChangeRecord, status_code=201)
def create_run(req: RunCreate):
    try:
        return runs.create_run(req)
    except runs.InputError as e:
        raise HTTPException(status_code=422, detail=str(e))


@router.get("/runs", response_model=list[ChangeRecord])
def list_runs():
    return runs.list_runs()


@router.get("/runs/{run_id}", response_model=ChangeRecord)
def get_run(run_id: str):
    r = runs.get_run(run_id)
    if not r:
        raise HTTPException(status_code=404, detail="Run not found")
    return r


@router.post("/uploads", status_code=201)
async def upload(file: UploadFile = File(...)):
    if not (file.filename or "").lower().endswith(".zip"):
        raise HTTPException(status_code=422, detail="Upload the IRS schema and business rule ZIP file")
    return {"name": runs.save_upload(file.filename, await file.read())}


@router.post("/runs/{run_id}/execute", response_model=ChangeRecord, status_code=202)
def execute_run(run_id: str, background: BackgroundTasks, executor: str | None = None):
    """Start the orchestrator. Poll GET /runs/{id} for progress."""
    rec = runs.get_run(run_id)
    if not rec:
        raise HTTPException(status_code=404, detail="Run not found")
    try:
        ex = get_executor(executor)
        orchestrator.preflight(rec, ex)
    except (orchestrator.PreflightError, PlaceholderError, ValueError) as e:
        raise HTTPException(status_code=422, detail=str(e))
    if rec.id in orchestrator._active:
        raise HTTPException(status_code=409, detail="Run is already executing")

    def job():
        try:
            orchestrator.execute(runs.get_run(run_id), runs.save_run, ex)
        except Exception as e:  # surface unexpected errors on the record instead of losing them
            r = runs.get_run(run_id)
            r.status = r.status.FAILED
            r.notes.append(f"Orchestrator error: {e}")
            runs.save_run(r)

    background.add_task(job)
    return rec
