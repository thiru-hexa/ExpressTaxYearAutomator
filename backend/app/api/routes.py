from fastapi import APIRouter, HTTPException

from app.models.schemas import ChangeRecord, OptionInfo, RunCreate, RunOption
from app.services import runs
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
