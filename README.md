# ETT Tax Year Automator

Pilot of the proposal "Automating IRS schema, business rule, prefile and tax year changes".

- `backend/`  FastAPI service: run options, locked playbooks (`playbooks/`), commit ID registry (`registry/`), change records.
- `frontend/` Angular app: run intake (pick option, supply only its inputs) and run list.

## Run
    cd backend  && .venv\Scripts\activate && uvicorn app.main:app --reload --port 8000
    cd frontend && npm start              # http://localhost:4200

Agent orchestration (Claude Code sub-agents, PR creation, docs generation) is not built yet; runs currently produce a change record only.
