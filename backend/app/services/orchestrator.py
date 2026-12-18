"""Orchestrator: runs one locked playbook against the target repo.

Rules enforced here (not left to the agents):
- only the chosen option's playbook is loaded; each step is its own work item
- every work item runs in its own agent session on a work branch, and is committed on its own
- after each work item the changed files are compared with the playbook's allowed list;
  anything else discards the work item's changes and stops the run
- an agent that cannot do a step as written ends its answer with `STOP: <reason>`; the run stops
- the project location is bootstrapped first (clone if empty, base branch, work branch, open in VS Code)
- the project is built before the first step and after every change; a broken build gets a bounded number
  of fix attempts by the agent, then the work item is discarded and the run fails
- deterministic checks (tests) run after the agents; agents never push or merge
- database scripts are drafted as files only and never executed
"""
import sys
import threading
from pathlib import Path

from app.core.config import BASE_DIR, settings
from app.models.schemas import (ChangeRecord, CheckResult, RunOption, RunStatus, StepResult,
                                StepStatus)
from app.services import build as builder
from app.services import unpack, versions, xsdgen
from app.services import gitops, pullrequests, workspace
from app.services.executors import Executor, get_executor
from app.services.globs import disallowed
from app.services.placeholders import context, render
from app.services.playbooks import load_playbook

_active: set[str] = set()
_lock = threading.Lock()

# Vetted helper the schema step may run. The agent may not write or run scripts of its own: headless sessions
# cannot ask for approval, so every allowed command is listed up front.
NORMALIZER = f"{Path(sys.executable).as_posix()} {(BASE_DIR / 'tools' / 'normalize_schema.py').as_posix()}"

def _shell_rules(cmd_prefix: str) -> list[str]:
    """A headless session on Windows uses the PowerShell tool (no Bash tool), elsewhere Bash: allow both."""
    return [f"Bash({cmd_prefix}:*)", f"PowerShell({cmd_prefix}:*)"]


BASE_TOOLS = ["Read", "Grep", "Glob", "Edit", "Write"] + [
    r for c in ("git log", "git show", "git diff", "git status") for r in _shell_rules(c)]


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


def _prompt(rec: ChangeRecord, pb: dict, item: dict, ctx: dict, schema_dir: Path | None, generated: Path | None = None) -> str:
    refs = ", ".join(rec.reference_commit_ids) or "none (use the prior-year file history in git)"
    lines = [
        f"You are a sub-agent of the ETT tax year automator. Playbook: {pb['name']}. Form {rec.form.value}, tax year {ctx['YYYY']}.",
        f"Do ONLY this one step, exactly as written:\n  [{item['id']}] {render(item['title'], ctx)}\n  {render(item['detail'], ctx)}",
        f"Reference commit IDs (the pattern to copy; inspect with `git show <id>`): {refs}.",
        "Copy last year's change and re-point it to the new year. Do not refactor, fix unrelated things or add steps.",
        "You may ONLY create or edit files matching these patterns:\n" + "\n".join(f"  - {a}" for a in item["allowed"]),
        "Do not commit, push, run database scripts, or touch any other file.",
        "You cannot write or run scripts of your own and cannot ask for approval. Bash is limited to read-only git commands "
        "and the helper commands named in this prompt. Use Read/Edit/Write for everything else.",
        "The project is built after your change (MSBuild); the change must compile. Do not run the build yourself.",
        "If the step cannot be done exactly as written, or an input is missing or does not match, change nothing "
        "and end your answer with a line `STOP: <reason>`. Never guess a value (Software IDs, passwords, dates).",
    ]
    if schema_dir:
        lines.append(
            f"The IRS schema and business rule ZIP was already unpacked for you (do not unzip anything) into:\n  {schema_dir}\n"
            "Files:\n" + "\n".join(f"  - {f}" for f in unpack.listing(schema_dir)) +
            "\nRead them from there; you may run `xsd` on them. Write generated files into the repo only.")
    if item.get("uses_tool") == "normalize_schema":
        lines.append(
            "Helper for the mechanical edits (the only script you may run). Run it as one plain command, exactly like this, "
            "with no pipes, wrappers, `&`, or `$()`:\n"
            f"  inspect: {NORMALIZER} inspect --input <raw.cs>\n"
            f"  write:   {NORMALIZER} normalize --input <raw.cs> --output <repo path of the new .cs> --namespace <ns> "
            "--list-fields A,B --string-fields C,D\n"
            "Decide the field names by comparing `inspect` output with how last year's schema file in the repo treats the same "
            "properties (List<T> instead of T[]; string instead of System.DateTime). Do NOT hand-edit the file for these. "
            "Re-run the tool with a corrected field list if it reports NOT FOUND, then review with Read/Grep.")
    if generated:
        lines.append(f"xsd.exe was already run for you; the raw generated class is at:\n  {generated}\n"
                     "Do not run xsd. Copy it into the repo under the new name and normalise it as the step says.")
    if item.get("db"):
        db = item["db"]
        lines.append(f"Write the SQL as FILES under the allowed sql/ path, with a matching rollback file; target database {db['database']}. "
                     "Statement patterns:\n" + "\n".join(f"  - {render(q, ctx)}" for q in db["statements"]))
    return "\n\n".join(lines)


def _tools(item: dict) -> list[str]:
    tools = list(BASE_TOOLS)
    if item.get("uses_tool") == "normalize_schema":
        tools += _shell_rules(NORMALIZER)
    return tools


def preflight(rec: ChangeRecord, executor: Executor) -> Path | None:
    """Quick synchronous validation. Heavy work (clone, branch, build) happens inside the run."""
    if rec.status not in (RunStatus.READY, RunStatus.STOPPED, RunStatus.FAILED):
        raise PreflightError(f"Run is {rec.status.value}; only ready, stopped or failed runs can be executed")
    context(rec)  # raises if tax_year is missing
    if rec.option in (RunOption.PREFILE, RunOption.TAX_YEAR) and not rec.reference_commit_ids:
        raise PreflightError("No reference commit IDs on this run")
    if not executor.needs_repo:
        return None
    path = workspace.validate_location(rec.project_location or (str(settings.target_repo) if settings.target_repo else None))
    rec.project_location = str(path)
    try:
        builder.find_msbuild()
        if load_playbook(rec.option).get("generate_schema") or rec.option == RunOption.PREFILE:
            xsdgen.find_xsd()
    except (builder.BuildToolError, xsdgen.XsdError) as e:
        raise PreflightError(str(e)) from None
    return path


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


def _buildable(files: list[str]) -> bool:
    return any(not f.startswith(("sql/", "docs/")) for f in files)


def _execute(rec: ChangeRecord, save, executor: Executor, location: Path | None) -> ChangeRecord:
    pb = load_playbook(rec.option)
    ctx = context(rec)
    items = _work_items(rec.option, pb)
    setup, bcfg = pb.get("setup", {}), pb.get("build", {})
    schema_dir: Path | None = None

    rec.executor = executor.name
    rec.checks = []
    rec.notes = []
    rec.human_steps = [render(h, ctx) for h in pb.get("human_steps", [])]
    rec.steps = [StepResult(id=i["id"], title=render(i["title"], ctx)) for i in items]
    rec.status = RunStatus.RUNNING
    save(rec)

    if rec.schema_zip_name and "schema_zip_name" in pb.get("inputs", []):
        try:
            schema_dir = unpack.unpack(settings.data_dir / "uploads" / Path(rec.schema_zip_name).name,
                                       settings.data_dir / "runs" / rec.id / "schema")
            rec.notes.append(f"Unpacked {rec.schema_zip_name}: {len(unpack.listing(schema_dir, 10**6))} files")
        except unpack.UnpackError as e:
            return _fail(rec, save, f"Could not unpack the schema ZIP: {e}")
        save(rec)

    generated: Path | None = None
    if schema_dir and pb.get("generate_schema"):
        try:
            generated = xsdgen.generate(schema_dir, rec.form.value, settings.data_dir / "runs" / rec.id / "generated")
            rec.notes.append(f"xsd.exe generated {generated.name} ({generated.stat().st_size // 1024} KB)")
        except xsdgen.XsdError as e:
            return _fail(rec, save, str(e))
        save(rec)

    repo: Path | None = None
    target = bcfg.get("project")
    if location:
        try:
            repo = workspace.prepare(rec, setup, ctx, render)
        except workspace.WorkspaceError as e:
            return _fail(rec, save, f"Workspace setup failed: {e}")
        save(rec)
        proj = workspace.project_dir(repo, setup.get("open_project"))
        if settings.open_in_vscode:
            rec.notes.append(workspace.open_in_vscode(repo, proj))
        ok, out = builder.build(repo, target) if target else (True, "")
        if not ok:
            rec.notes.append("Baseline build of the base branch fails, so changes cannot be verified:\n" + out)
            return _fail(rec, save, f"Build of {setup.get('base_branch') or settings.base_branch} failed before any change")
        rec.notes.append(f"Baseline build passed ({target})")
        mode = pb.get("schema_reference")
        if mode:
            try:
                ctx.update(versions.resolve(repo, rec.form.value, rec.tax_year, rec.schema_version, mode))
            except versions.VersionError as e:
                return _fail(rec, save, str(e))
            what = "previous version of the same tax year" if mode == "same_year" else "latest schema of the prior tax year"
            rec.notes.append(f"Building on the {what}: {ctx['PREVFILE']} ({ctx['PREVNS']})")
            intro = versions.introducing_commit(repo, ctx["PREVFILE"])
            if intro and intro not in rec.reference_commit_ids:
                rec.reference_commit_ids.append(intro)
                rec.notes.append(f"Reference commit added (introduced {ctx['PREVFILE']}): {intro}")
            for it, res in zip(items, rec.steps):
                res.title = render(it["title"], ctx)
            rec.human_steps = [render(h, ctx) for h in pb.get("human_steps", [])]
        save(rec)
    else:
        rec.notes.append(f"Dry run. Would use branch {render(setup.get('branch', ''), ctx)} from "
                         f"{setup.get('base_branch') or settings.base_branch}; project location {rec.project_location or '(not set)'} "
                         f"would be cloned from {settings.repo_url or setup.get('repo_url')} if empty; would build {target} after every change.")

    for item, res in zip(items, rec.steps):
        if rec.form.value not in item.get("applies_to", [rec.form.value]):
            res.status = StepStatus.SKIPPED
            res.output = f"Only applies to form(s) {', '.join(item['applies_to'])}"
            continue
        res.status = StepStatus.RUNNING
        save(rec)
        prompt = _prompt(rec, pb, item, ctx, schema_dir, generated)
        extra = [d for d in (schema_dir, generated.parent if generated else None) if d]
        out = executor.run(prompt, repo, _tools(item), extra_dirs=extra)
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
            problem = _verify(rec, res, item, repo, target, prompt, executor, extra)
            if problem:
                _discard_all(repo)
                res.status, rec.status = StepStatus.FAILED, RunStatus.FAILED
                rec.notes.append(problem)
                break
            if res.changed_files:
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


def _fail(rec: ChangeRecord, save, note: str) -> ChangeRecord:
    rec.status = RunStatus.FAILED
    rec.notes.append(note)
    save(rec)
    return rec


def _verify(rec, res, item, repo, target, prompt, executor, extra=None) -> str | None:
    """Allowed-files check, then build; lets the agent fix a broken build a bounded number of times.
    Returns a problem description, or None when the work item is clean and builds."""
    for attempt in range(settings.build_fix_attempts + 1):
        changed = gitops.changed_files(repo)
        bad = disallowed(changed, item["allowed"])
        if bad:
            return f"Step {res.id} changed files outside the playbook's allowed list; changes discarded: {', '.join(bad)}"
        res.changed_files = changed
        if not changed or not target or not _buildable(changed):
            res.build_ok = None if not changed else True
            return None
        ok, out = builder.build(repo, target)
        res.build_ok = ok
        if ok:
            return None
        if attempt == settings.build_fix_attempts:
            return f"Step {res.id}: build still failing after {attempt} fix attempt(s); changes discarded.\n{out}"
        fix = executor.run(
            prompt + "\n\nYour change does not compile. Fix ONLY what is needed, within the same allowed files, "
                     "and keep the step's intent. Build errors:\n" + out, repo, _tools(item), extra_dirs=extra)
        res.output = (res.output + "\n--- build fix attempt ---\n" + fix.output)[-6000:]
        if not fix.ok:
            return f"Step {res.id}: agent failed while fixing the build.\n{out}"
    return None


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
