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
    assert [s.status for s in rec.steps if s.id == "s9"] == [StepStatus.SKIPPED]


def test_option2_has_its_own_new_tax_year_schema_steps(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    rec = orchestrator.execute(_rec(RunOption.PREFILE), lambda r: None, DryRunExecutor())
    ids = [s.id for s in rec.steps]
    assert "p19" not in ids and "ps2" in ids and not any(i.startswith("o1.") for i in ids)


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

    def run(self, prompt, cwd, tools, extra_dirs=None):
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


def _seed_schema(repo, name="Return2290TY2027V1_0.cs"):
    """Option 1 builds on an existing version of the same tax year, so the repo needs one."""
    d = repo / "ExpressExcise.Efile.BO" / "IRSSchema"
    d.mkdir(parents=True, exist_ok=True)
    (d / name).write_text("// seed")
    subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "seed schema"], cwd=repo, check=True)


def _setup(tmp_path, monkeypatch):
    repo, sha = _repo(tmp_path)
    monkeypatch.setattr(settings, "data_dir", tmp_path / "data")
    monkeypatch.setattr(settings, "open_in_vscode", False)
    monkeypatch.setattr(settings, "create_pr", False)
    monkeypatch.setattr(orchestrator.builder, "find_msbuild", lambda: "msbuild")
    monkeypatch.setattr(orchestrator.xsdgen, "find_xsd", lambda: "xsd")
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
    _seed_schema(src)
    monkeypatch.setattr(settings, "repo_url", str(src))
    dest = tmp_path / "fresh" / "ETT"          # does not exist yet
    rec.project_location = str(dest)
    rec.option, rec.schema_zip_name, rec.schema_version = RunOption.SCHEMA_RULES, None, "1.3"
    rec.reference_commit_ids = []
    _one_step(monkeypatch)
    out = orchestrator.execute(rec, lambda r: None, FakeAgent("ok"))
    assert (dest / ".git").exists() and out.status == RunStatus.IN_REVIEW, out.notes
    assert out.branch == "schema-businessrule-changes-form2290-1.3"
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


# ---- IRS ZIP is unpacked by the orchestrator, outside the repo ----
import zipfile

from app.services import unpack


def _make_zip(path, files):
    with zipfile.ZipFile(path, "w") as z:
        for n, data in files.items():
            z.writestr(n, data)


def test_unpack_handles_nested_zips(tmp_path):
    inner = tmp_path / "in.zip"
    _make_zip(inner, {"Return2290.xsd": "<xsd/>"})
    outer = tmp_path / "out.zip"
    with zipfile.ZipFile(outer, "w") as z:
        z.write(inner, "efile2290_2026v1.3.zip")
        z.writestr("readme.txt", "x")
    dest = unpack.unpack(outer, tmp_path / "dest")
    assert (dest / "efile2290_2026v1.3" / "Return2290.xsd").exists()
    assert not list(dest.rglob("*.zip"))


def test_unpack_rejects_path_traversal(tmp_path):
    z = tmp_path / "bad.zip"
    _make_zip(z, {"../evil.txt": "x"})
    with pytest.raises(unpack.UnpackError):
        unpack.unpack(z, tmp_path / "d")


def test_agent_gets_unpacked_zip_folder_not_the_zip(tmp_path, monkeypatch):
    repo, rec = _setup(tmp_path, monkeypatch)
    (tmp_path / "data" / "uploads").mkdir(parents=True)
    _make_zip(tmp_path / "data" / "uploads" / "s.zip", {"Return2290.xsd": "<xsd/>"})
    _seed_schema(repo)
    rec.option, rec.schema_zip_name, rec.reference_commit_ids, rec.schema_version = RunOption.SCHEMA_RULES, "s.zip", [], "1.3"
    seen = {}

    def fake_generate(schema_dir, form, out_dir):
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / f"Return{form}.cs").write_text("// generated")
        return out_dir / f"Return{form}.cs"

    monkeypatch.setattr(orchestrator.xsdgen, "generate", fake_generate)

    class Spy(FakeAgent):
        def run(self, prompt, cwd, tools, extra_dirs=None):
            seen.update(prompt=prompt, extra=extra_dirs)
            return ExecResult(True, "done")

    monkeypatch.setattr(orchestrator, "_work_items", lambda o, p: [
        {"id": "x1", "title": "t", "detail": "d", "allowed": ["x/**"], "db": None}])
    orchestrator.execute(rec, lambda r: None, Spy("ok"))
    schema_dir, gen_dir = seen["extra"]
    assert (gen_dir / "Return2290.cs").exists() and "Return2290.cs" in seen["prompt"] and "Do not run xsd" in seen["prompt"]
    assert (schema_dir / "Return2290.xsd").exists() and str(repo) not in str(schema_dir)
    assert "Return2290.xsd" in seen["prompt"] and "do not unzip" in seen["prompt"]


def test_missing_zip_fails_clearly(tmp_path, monkeypatch):
    repo, rec = _setup(tmp_path, monkeypatch)
    rec.option, rec.schema_zip_name, rec.reference_commit_ids = RunOption.SCHEMA_RULES, "nope.zip", []
    out = orchestrator.execute(rec, lambda r: None, FakeAgent("ok"))
    assert out.status == RunStatus.FAILED and "schema ZIP" in out.notes[-1]


def test_missing_xsd_exe_is_a_preflight_error(tmp_path, monkeypatch):
    repo, rec = _setup(tmp_path, monkeypatch)
    rec.option, rec.reference_commit_ids = RunOption.SCHEMA_RULES, []
    def nope():
        raise orchestrator.xsdgen.XsdError("xsd.exe not found; install the .NET Framework SDK or set ETT_XSD_PATH")
    monkeypatch.setattr(orchestrator.xsdgen, "find_xsd", nope)
    with pytest.raises(orchestrator.PreflightError, match="xsd.exe"):
        orchestrator.preflight(rec, FakeAgent("ok"))


def test_xsd_generation_failure_fails_run(tmp_path, monkeypatch):
    repo, rec = _setup(tmp_path, monkeypatch)
    (tmp_path / "data" / "uploads").mkdir(parents=True)
    _make_zip(tmp_path / "data" / "uploads" / "s.zip", {"other.xsd": "<x/>"})
    rec.option, rec.schema_zip_name, rec.reference_commit_ids = RunOption.SCHEMA_RULES, "s.zip", []
    monkeypatch.undo() if False else None
    monkeypatch.setattr(orchestrator.xsdgen, "generate", orchestrator.xsdgen.generate)
    out = orchestrator.execute(rec, lambda r: None, FakeAgent("ok"))
    assert out.status == RunStatus.FAILED and "Return2290.xsd not found" in out.notes[-1]


# ---- schema helper: the only script the agent may run ----
def test_helper_is_allowed_only_for_steps_that_use_it():
    with_tool = orchestrator._tools({"detail": "d", "uses_tool": "normalize_schema"})
    assert any(t.startswith("Bash(") and "normalize_schema.py" in t for t in with_tool)
    assert any(t.startswith("PowerShell(") and "normalize_schema.py" in t for t in with_tool)
    assert "PowerShell(git log:*)" in orchestrator._tools({"detail": "d"})
    assert not any("normalize_schema.py" in t for t in orchestrator._tools({"detail": "d"}))
    assert not any(t in ("Bash", "Bash(python:*)") for t in with_tool)


def test_normalizer_wraps_namespace_and_converts_only_requested_fields(tmp_path):
    raw = tmp_path / "raw.cs"
    raw.write_text("""//header
using System.Xml.Serialization;

public partial class A {
    private B[] itemsField;
    private System.DateTime tsField;
    private System.DateTime otherField;

    public B[] Items {
        get { return this.itemsField; }
    }
    public System.DateTime Ts {
        get { return this.tsField; }
    }
    public System.DateTime Other {
        get { return this.otherField; }
    }
}
""", encoding="utf-8")
    out = tmp_path / "o" / "R.cs"
    import sys
    tool = Path(__file__).resolve().parents[1] / "tools" / "normalize_schema.py"
    p = subprocess.run([sys.executable, str(tool), "normalize", "--input", str(raw), "--output", str(out),
                        "--namespace", "N.S2026V1_3", "--list-fields", "Items", "--string-fields", "Ts"],
                       capture_output=True, text=True)
    assert p.returncode == 0, p.stdout + p.stderr
    t = out.read_text(encoding="utf-8-sig")
    assert "namespace N.S2026V1_3" in t and "using System.Collections.Generic;" in t
    assert "private List<B> itemsField;" in t and "public List<B> Items {" in t
    assert "public string Ts {" in t and "private string tsField;" in t
    assert "public System.DateTime Other" in t          # not requested -> untouched
    bad = subprocess.run([sys.executable, str(tool), "normalize", "--input", str(raw), "--output", str(out),
                          "--namespace", "N", "--list-fields", "Nope"], capture_output=True, text=True)
    assert bad.returncode == 2 and "NOT FOUND" in bad.stdout


def test_normalizer_converts_jagged_arrays_to_flat_lists(tmp_path):
    import sys
    raw = tmp_path / "raw.cs"
    raw.write_text("""using System.Xml.Serialization;

public partial class SuspendedVINInfoType {
    private VINDetail[][] suspendedVINInfoField;

    [System.Xml.Serialization.XmlArrayItemAttribute("VINDetail", typeof(VINDetail), IsNullable=false)]
    public VINDetail[][] SuspendedVINInfo {
        get { return this.suspendedVINInfoField; }
        set { this.suspendedVINInfoField = value; }
    }
}
""", encoding="utf-8")
    tool = Path(__file__).resolve().parents[1] / "tools" / "normalize_schema.py"
    ins = subprocess.run([sys.executable, str(tool), "inspect", "--input", str(raw)], capture_output=True, text=True)
    assert "VINDetail[][] (jagged" in ins.stdout
    out = tmp_path / "o.cs"
    p = subprocess.run([sys.executable, str(tool), "normalize", "--input", str(raw), "--output", str(out),
                        "--namespace", "N", "--list-fields", "SuspendedVINInfo"], capture_output=True, text=True)
    assert p.returncode == 0 and "from jagged array" in p.stdout, p.stdout
    t = out.read_text(encoding="utf-8-sig")
    assert "private List<VINDetail> suspendedVINInfoField;" in t and "public List<VINDetail> SuspendedVINInfo {" in t
    assert "[][]" not in t and 'XmlArrayItemAttribute("VINDetail"' in t      # attribute kept as last year's file has it
