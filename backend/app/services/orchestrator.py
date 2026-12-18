"""Orchestrator: runs one locked playbook against the target repo.

Rules enforced here (not left to the agents):
- only the chosen option's playbook is loaded; each step is its own work item
- every work item runs in its own agent session on a work branch, and is committed on its own
- after each work item the changed files are compared with the playbook's allowed list;
  anything else discards the work item's changes and stops the run
- an agent that cannot do a step as written ends its answer with `STOP: <reason>`; the run stops
- deterministic checks (build, tests) run after the agents; agents never push or merge
- database scripts are drafted as files only and never executed
"""
import threading
from pathlib import Path

from app.core.config import settings
from app.models.schemas import (ChangeRecord, CheckResult, RunOption, RunStatus, StepResult,
                                StepStatus)
from app.services import gitops, pullrequests
from app.services.executors import Executor, get_executor
from app.services.globs import disallowed
from app.services.placeholders import context, render
from app.services.playbooks import load_playbook

_active: set[str] = set()
_lock = threading.Lock()

BASE_TOOLS = ["Read", "Grep", "Glob", "Edit", "Write",
              "Bash(git log:*)", "Bash(git show:*)", "Bash(git diff:*)", "Bash(git status:*)"]


class PreflightError(ValueError):
    pass


def _work_items(option: RunOption, pb: dict) -> list[dict]:
    items = []
    included = None
    if pb.get("includes_playbook"):
        included = load_playbook(RunOption.SCHEMA_RULES)
    for s in pb["steps"]:
        if included and s.get("area") == "schema":
            continue  # replaced by the included playbook's own steps below
        items.append({**s, "allowed": pb["allowed_files"], "db": pb.get("db_script") if s.get("area") == "database" else None})
    if included:
        for s in included["steps"]:
            items.append({**s, "id": f"o1.{s['id']}", "allowed": included["allowed_files"], "db": None})
    return items


def _prompt(rec: ChangeRecord, pb: dict, item: dict, ctx: dict, zip_path: Path | None) -> str:
    refs = ", ".join(rec.reference_commit_ids) or "none (use the prior-year file history in git)"
    lines = [
        f"You are a sub-agent of the ETT tax year automator. Playbook: {pb['name']}. Form {rec.form.value}, tax year {ctx['YYYY']}.",
        f"Do ONLY this one step, exactly as written:\n  [{item['id']}] {render(item['title'], ctx)}\n  {render(item['detail'], ctx)}",
        f"Reference commit IDs (the pattern to copy; inspect with `git show <id>`): {refs}.",
        "Copy last year's change and re-point it to the new year. Do not refactor, fix unrelated things or add steps.",
        "You may ONLY create or edit files matching these patterns:\n" + "\n".join(f"  - {a}" for a in item["allowed"]),
        "Do not commit, push, run database scripts, or touch any other file.",
        "If the step cannot be done exactly as written, or an input is missing or does not match, change nothing "
        "and end your answer with a line `STOP: <reason>`. Never guess a value (Software IDs, passwords, dates).",
    ]
    if zip_path:
        lines.append(f"IRS schema and business rule ZIP: {zip_path}")
    if item.get("db"):
        db = item["db"]
        lines.append(f"Write the SQL as FILES under the allowed sql/ path, with a matching rollback file; target database {db['database']}. "
                     "Statement patterns:\n" + "\n".join(f"  - {render(q, ctx)}" for q in db["statements"]))
    return "\n\n".join(lines)


def _tools(item: dict) -> list[str]:
    tools = list(BASE_TOOLS)
    if "xsd /c" in item.get("detail", ""):
        tools.append("Bash(xsd:*)")
    return tools


def preflight(rec: ChangeRecord, executor: Executor) -> Path | None:
    if rec.status not in (RunStatus.READY, RunStatus.STOPPED, RunStatus.FAILED):
        raise PreflightError(f"Run is {rec.status.value}; only ready, stopped or failed runs can be executed")
    context(rec)  # raises if tax_year is missing
    if rec.option in (RunOption.PREFILE, RunOption.TAX_YEAR) and not rec.reference_commit_ids:
        raise PreflightError("No reference commit IDs on this run")
    if not executor.needs_repo:
        return None
    repo = settings.target_repo
    if not repo or not (Path(repo) / ".git").exists():
        raise PreflightError("ETT_TARGET_REPO must point to a git working copy of the ETT code")
    repo = Path(repo)
    if not gitops.is_clean(repo):
        raise PreflightError("Target repo has uncommitted changes; commit or stash them first")
    missing = [c for c in rec.reference_commit_ids if not gitops.commit_exists(repo, c)]
    if missing:
        raise PreflightError(f"Reference commits not found in target repo: {', '.join(missing)}")
    return repo


def execute(rec: ChangeRecord, save, executor: Executor | None = None) -> ChangeRecord:
    """Run the playbook. `save(rec)` persists the change record after every state change."""
    executor = executor or get_executor()
    with _lock:
        if rec.id in _active:
            raise PreflightError("Run is already executing")
        repo = preflight(rec, executor)
        _active.add(rec.id)
    try:
        return _execute(rec, save, executor, repo)
    finally:
        _active.discard(rec.id)


def _execute(rec: ChangeRecord, save, executor: Executor, repo: Path | None) -> ChangeRecord:
    pb = load_playbook(rec.option)
    ctx = context(rec)
    items = _work_items(rec.option, pb)
    zip_path = (settings.data_dir / "uploads" / rec.schema_zip_name) if rec.schema_zip_name else None
    if zip_path and not zip_path.exists():
        zip_path = None

    rec.executor = executor.name
    rec.checks = []
    rec.human_steps = [render(h, ctx) for h in pb.get("human_steps", [])]
    rec.steps = [StepResult(id=i["id"], title=render(i["title"], ctx)) for i in items]
    rec.status = RunStatus.RUNNING
    if repo:
        rec.branch = f"ett/{rec.id}-{pb['name']}"
        if not rec.base_branch:
            rec.base_branch = gitops.git(repo, "rev-parse", "--abbrev-ref", "HEAD").strip()
        gitops.git(repo, "checkout", "-B", rec.branch)
    save(rec)

    for item, res in zip(items, rec.steps):
        if rec.form.value not in item.get("applies_to", [rec.form.value]):
            res.status = StepStatus.SKIPPED
            res.output = f"Only applies to form(s) {', '.join(item['applies_to'])}"
            continue
        res.status = StepStatus.RUNNING
        save(rec)
        out = executor.run(_prompt(rec, pb, item, ctx, zip_path), repo, _tools(item))
        res.output = out.output[-6000:]
        if not out.ok:
            res.status, rec.status = StepStatus.FAILED, RunStatus.FAILED
            _discard_all(repo)
            break
        last = out.output.strip().splitlines()[-1].strip() if out.output.strip() else ""
        if last.startswith("STOP:"):
            res.status, rec.status = StepStatus.STOPPED, RunStatus.STOPPED
            rec.notes.append(f"Step {res.id} stopped: {last}")
            _discard_all(repo)
            break
        if repo:
            changed = gitops.changed_files(repo)
            bad = disallowed(changed, item["allowed"])
            if bad:
                _discard_all(repo)
                res.status, rec.status = StepStatus.FAILED, RunStatus.FAILED
                rec.notes.append(f"Step {res.id} changed files outside the playbook's allowed list; changes discarded: {', '.join(bad)}")
                break
            res.changed_files = changed
            if changed:
                res.commit = gitops.commit_all(
                    repo, f"[ETT-{rec.id}] {res.id}: {res.title}\n\nPlaybook: {pb['name']}\n"
                          f"Reference-Commits: {', '.join(rec.reference_commit_ids) or '-'}")
        res.status = StepStatus.DONE
        save(rec)

    if rec.status == RunStatus.RUNNING:
        rec.checks = _run_checks(repo)
        rec.status = RunStatus.IN_REVIEW if repo else RunStatus.READY
        if repo and not all(c.ok for c in rec.checks):
            rec.status = RunStatus.FAILED
            rec.notes.append("Deterministic checks failed; see check output")
        elif not repo:
            rec.notes.append("Dry run: plan and prompts recorded, no code changed. Status stays ready.")
        rec.pr_description_file = _write_pr_description(rec, pb)
        if rec.status == RunStatus.IN_REVIEW and settings.create_pr:
            try:
                rec.pr_url = pullrequests.open_pull_request(rec, repo)
            except (pullrequests.PullRequestError, gitops.GitError) as e:
                rec.notes.append(f"Pull request not created: {e}. Retry with POST /api/runs/{rec.id}/pull-request")
    save(rec)
    return rec


def _discard_all(repo: Path | None) -> None:
    if repo:
        gitops.discard(repo, gitops.changed_files(repo))


def _run_checks(repo: Path | None) -> list[CheckResult]:
    import subprocess
    if not repo:
        return []
    results = []
    for cmd in settings.check_commands:
        p = subprocess.run(cmd, cwd=repo, shell=True, capture_output=True, text=True, encoding="utf-8")
        results.append(CheckResult(command=cmd, ok=p.returncode == 0, output=((p.stdout or "") + (p.stderr or ""))[-3000:]))
    return results


def _write_pr_description(rec: ChangeRecord, pb: dict) -> str:
    d = settings.data_dir / "runs"
    d.mkdir(parents=True, exist_ok=True)
    path = d / f"{rec.id}.pr.md"
    L = [f"# {pb['name']}: Form {rec.form.value} tax year {rec.tax_year}", "",
         f"Run `{rec.id}` · branch `{rec.branch or '-'}` · executor `{rec.executor}`",
         f"Reference commits: {', '.join(rec.reference_commit_ids) or '-'}", "", "## Work items"]
    for s in rec.steps:
        L.append(f"- [{s.status.value}] **{s.id}** {s.title}" + (f" (`{s.commit}`, {len(s.changed_files)} files)" if s.commit else ""))
    if rec.checks:
        L += ["", "## Checks"] + [f"- {'PASS' if c.ok else 'FAIL'} `{c.command}`" for c in rec.checks]
    if rec.human_steps:
        L += ["", "## Needs a person (not automated)"] + [f"- {h}" for h in rec.human_steps]
    L += ["", "Agents cannot merge. SQL scripts and config values need developer approval before any environment."]
    path.write_text("\n".join(L), encoding="utf-8")
    return str(path)
