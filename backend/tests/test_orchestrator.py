import subprocess
from pathlib import Path

import pytest

from app.core.config import settings
from app.models.schemas import ChangeRecord, Form, RunOption, RunStatus, StepStatus
from app.services import orchestrator, runs
from app.services.executors import DryRunExecutor, ExecResult
from app.services.globs import disallowed, matches_any


def test_globs():
    assert matches_any("ExpressExcise.Efile.Core/BLL/BusinessValidations/Form2290_TY2027Validations.cs",
                       ["ExpressExcise.Efile.Core/BLL/BusinessValidations/**"])
    assert matches_any("a/b/Web.config", ["a/*/Web.config"])
    assert not matches_any("a/b/c/Web.config", ["a/*/Web.config"])
    assert disallowed(["x/ok.cs", "x/bad.cs"], ["x/ok.cs"]) == ["x/bad.cs"]


def _rec(option=RunOption.TAX_YEAR, year=2027, form=Form.F2290):
    return ChangeRecord(id="t1", option=option, form=form, tax_year=year, reference_commit_ids=["abc1234"],
                        schema_zip_name=None, schema_version="1.0", playbook="x", status=RunStatus.READY)


def test_dry_run_plans_all_steps(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    saved = []
    rec = orchestrator.execute(_rec(), lambda r: saved.append(r.status), DryRunExecutor())
    assert rec.status == RunStatus.READY and len(rec.steps) == 13
    assert all(s.status == StepStatus.DONE for s in rec.steps)
    assert "2027" in rec.steps[0].output and "{YYYY}" not in rec.steps[0].output
    assert rec.human_steps and Path(rec.pr_description_file).exists()


def test_needs_tax_year():
    with pytest.raises(ValueError):
        orchestrator.preflight(_rec(year=None), DryRunExecutor())


def test_option1_skips_8849_only_step_for_2290(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    rec = orchestrator.execute(_rec(RunOption.SCHEMA_RULES), lambda r: None, DryRunExecutor())
    assert [s.status for s in rec.steps if s.id == "s12"] == [StepStatus.SKIPPED]


def test_option2_includes_option1_steps(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    rec = orchestrator.execute(_rec(RunOption.PREFILE), lambda r: None, DryRunExecutor())
    ids = [s.id for s in rec.steps]
    assert "p19" not in ids and "o1.s2" in ids


# ---- real git repo with a fake agent ----
def _repo(tmp_path):
    r = tmp_path / "repo"
    (r / "ExpressExcise.Web.App").mkdir(parents=True)
    (r / "ExpressExcise.Web.App" / "Web.config").write_text("TaxYear=2026\n")
    for c in (["init", "-q", "-b", "develop"], ["add", "-A"],
              ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "init"]):
        subprocess.run(["git", *c], cwd=r, check=True)
    sha = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=r, capture_output=True, text=True).stdout.strip()
    return r, sha


class FakeAgent:
    name, needs_repo = "fake", True

    def __init__(self, mode):
        self.mode, self.calls = mode, 0

    def run(self, prompt, cwd, tools):
        self.calls += 1
        if self.mode == "stop":
            return ExecResult(True, "can't\nSTOP: Software ID missing")
        f = "ExpressExcise.Web.App/Web.config" if self.mode == "ok" else "Secret/other.cs"
        (cwd / f).parent.mkdir(exist_ok=True)
        (cwd / f).write_text(f"edited {self.calls}\n")
        return ExecResult(True, "done")


BUILDS: list = []
BUILD_RESULTS: list = []   # queue of (ok, output); empty means success


def fake_build(repo, target):
    BUILDS.append(target)
    return BUILD_RESULTS.pop(0) if BUILD_RESULTS else (True, "")


def _setup(tmp_path, monkeypatch):
    repo, sha = _repo(tmp_path)
    monkeypatch.setattr(settings, "data_dir", tmp_path / "data")
    monkeypatch.setattr(settings, "open_in_vscode", False)
    monkeypatch.setattr(settings, "create_pr", False)
    monkeypatch.setattr(orchestrator.builder, "find_msbuild", lambda: "msbuild")
    BUILDS.clear()
    monkeypatch.setattr(orchestrator.builder, "build", fake_build)
    rec = _rec()
    rec.project_location = str(repo)
    rec.reference_commit_ids = [sha]
    return repo, rec


def test_allowed_change_is_committed_on_work_branch(tmp_path, monkeypatch):
    repo, rec = _setup(tmp_path, monkeypatch)
    monkeypatch.setattr(orchestrator, "_work_items", lambda o, p: [
        {"id": "x1", "title": "t", "detail": "d", "allowed": ["ExpressExcise.Web.App/Web.config"], "db": None}])
    out = orchestrator.execute(rec, lambda r: None, FakeAgent("ok"))
    assert out.status == RunStatus.IN_REVIEW and out.branch == "taxyear-changes-form2290-2027"
    assert out.steps[0].commit and out.steps[0].changed_files == ["ExpressExcise.Web.App/Web.config"]


def test_file_outside_allowed_list_fails_and_is_discarded(tmp_path, monkeypatch):
    repo, rec = _setup(tmp_path, monkeypatch)
    monkeypatch.setattr(orchestrator, "_work_items", lambda o, p: [
        {"id": "x1", "title": "t", "detail": "d", "allowed": ["ExpressExcise.Web.App/**"], "db": None}])
    out = orchestrator.execute(rec, lambda r: None, FakeAgent("bad"))
    assert out.status == RunStatus.FAILED and "Secret/other.cs" in out.notes[-1]
    assert not (repo / "Secret" / "other.cs").exists()


def test_stop_marker_halts_run(tmp_path, monkeypatch):
    repo, rec = _setup(tmp_path, monkeypatch)
    agent = FakeAgent("stop")
    out = orchestrator.execute(rec, lambda r: None, agent)
    assert out.status == RunStatus.STOPPED and agent.calls == 1
    assert out.steps[1].status == StepStatus.PENDING


def test_dirty_repo_refused(tmp_path, monkeypatch):
    repo, rec = _setup(tmp_path, monkeypatch)
    (repo / "dirty.txt").write_text("x")
    out = orchestrator.execute(rec, lambda r: None, FakeAgent("ok"))
    assert out.status == RunStatus.FAILED and "uncommitted" in out.notes[-1]


def test_non_empty_non_git_folder_refused(tmp_path, monkeypatch):
    _, rec = _setup(tmp_path, monkeypatch)
    d = tmp_path / "junk"
    d.mkdir()
    (d / "a.txt").write_text("x")
    rec.project_location = str(d)
    with pytest.raises(ValueError):
        orchestrator.preflight(rec, FakeAgent("ok"))


def test_empty_folder_is_cloned_and_work_branch_created(tmp_path, monkeypatch):
    src, rec = _setup(tmp_path, monkeypatch)
    monkeypatch.setattr(settings, "repo_url", str(src))
    dest = tmp_path / "fresh" / "ETT"          # does not exist yet
    rec.project_location = str(dest)
    rec.option, rec.schema_zip_name = RunOption.SCHEMA_RULES, "a.zip"
    rec.reference_commit_ids = []
    _one_step(monkeypatch)
    out = orchestrator.execute(rec, lambda r: None, FakeAgent("ok"))
    assert (dest / ".git").exists() and out.status == RunStatus.IN_REVIEW
    assert out.branch == "schema-businessrule-changes-form2290-1.0"
    assert subprocess.run(["git", "branch", "--show-current"], cwd=dest, capture_output=True, text=True).stdout.strip() == out.branch
    assert any("cloning" in n for n in out.notes)


def test_every_change_is_built(tmp_path, monkeypatch):
    repo, rec = _setup(tmp_path, monkeypatch)
    _one_step(monkeypatch)
    out = orchestrator.execute(rec, lambda r: None, FakeAgent("ok"))
    assert len(BUILDS) == 2          # baseline + after the step
    assert out.steps[0].build_ok is True


def test_broken_baseline_stops_before_any_change(tmp_path, monkeypatch):
    repo, rec = _setup(tmp_path, monkeypatch)
    BUILD_RESULTS.append((False, "x.cs(1,1): error CS0103: nope"))
    agent = FakeAgent("ok")
    out = orchestrator.execute(rec, lambda r: None, agent)
    assert out.status == RunStatus.FAILED and agent.calls == 0


def test_build_failure_gets_fix_attempt_then_passes(tmp_path, monkeypatch):
    repo, rec = _setup(tmp_path, monkeypatch)
    _one_step(monkeypatch)
    BUILD_RESULTS.extend([(True, ""), (False, "error CS1002"), (True, "")])  # baseline ok, build fails, fixed
    agent = FakeAgent("ok")
    out = orchestrator.execute(rec, lambda r: None, agent)
    assert out.status == RunStatus.IN_REVIEW and agent.calls == 2 and out.steps[0].commit


def test_build_still_broken_fails_and_discards(tmp_path, monkeypatch):
    repo, rec = _setup(tmp_path, monkeypatch)
    _one_step(monkeypatch)
    monkeypatch.setattr(settings, "build_fix_attempts", 1)
    BUILD_RESULTS.extend([(True, ""), (False, "error A"), (False, "error B")])
    out = orchestrator.execute(rec, lambda r: None, FakeAgent("ok"))
    assert out.status == RunStatus.FAILED and "still failing" in out.notes[-1]
    assert (repo / "ExpressExcise.Web.App" / "Web.config").read_text() == "TaxYear=2026\n"


# ---- pull request after a run ----
from app.services import pullrequests


def test_parse_github_remote():
    assert pullrequests.parse_github_remote("https://github.com/o/r.git") == ("o", "r")
    assert pullrequests.parse_github_remote("git@github.com:o/r.git") == ("o", "r")
    assert pullrequests.parse_github_remote("https://user@github.com/o/r") == ("o", "r")
    with pytest.raises(pullrequests.PullRequestError):
        pullrequests.parse_github_remote("https://gitlab.com/o/r.git")


def _one_step(monkeypatch):
    monkeypatch.setattr(orchestrator, "_work_items", lambda o, p: [
        {"id": "x1", "title": "t", "detail": "d", "allowed": ["ExpressExcise.Web.App/Web.config"], "db": None}])


def test_pr_opened_after_successful_run(tmp_path, monkeypatch):
    repo, rec = _setup(tmp_path, monkeypatch)
    _one_step(monkeypatch)
    subprocess.run(["git", "remote", "add", "origin", str(tmp_path / "remote.git")], cwd=repo, check=True)
    subprocess.run(["git", "init", "-q", "--bare", str(tmp_path / "remote.git")], check=True)
    calls = []
    monkeypatch.setattr(settings, "create_pr", True)
    monkeypatch.setattr(settings, "github_token", "x")
    monkeypatch.setattr(pullrequests, "parse_github_remote", lambda u: ("o", "r"))
    monkeypatch.setattr(pullrequests, "_api", lambda m, p, b=None: calls.append((m, p, b)) or ([] if m == "GET" else {"html_url": "https://github.com/o/r/pull/7"}))
    out = orchestrator.execute(rec, lambda r: None, FakeAgent("ok"))
    assert out.status == RunStatus.IN_REVIEW and out.pr_url.endswith("/pull/7")
    post = [c for c in calls if c[0] == "POST"][0][2]
    assert post["head"] == out.branch and post["base"] == "develop" and post["draft"] is True
    assert "Reference-Commits" not in post["body"] and "x1" in post["body"]
    # branch really was pushed
    assert out.branch in subprocess.run(["git", "branch"], cwd=tmp_path / "remote.git", capture_output=True, text=True).stdout


def test_failed_run_gets_no_pr(tmp_path, monkeypatch):
    repo, rec = _setup(tmp_path, monkeypatch)
    _one_step(monkeypatch)
    monkeypatch.setattr(pullrequests, "_api", lambda *a, **k: pytest.fail("must not call GitHub"))
    out = orchestrator.execute(rec, lambda r: None, FakeAgent("bad"))
    assert out.status == RunStatus.FAILED and out.pr_url is None


def test_pr_failure_does_not_fail_run(tmp_path, monkeypatch):
    repo, rec = _setup(tmp_path, monkeypatch)
    _one_step(monkeypatch)  # no remote configured -> push fails
    monkeypatch.setattr(settings, "create_pr", True)
    out = orchestrator.execute(rec, lambda r: None, FakeAgent("ok"))
    assert out.status == RunStatus.IN_REVIEW and out.pr_url is None
    assert "Pull request not created" in out.notes[-1]
