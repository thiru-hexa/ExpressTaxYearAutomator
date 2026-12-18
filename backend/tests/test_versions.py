import subprocess

import pytest

from app.models.schemas import RunOption, RunStatus
from app.services import orchestrator, versions
from tests.test_orchestrator import FakeAgent, _rec, _setup


def _schema_repo(root, names):
    d = root / "ExpressExcise.Efile.BO" / "IRSSchema"
    d.mkdir(parents=True, exist_ok=True)
    for n in names:
        (d / n).write_text("// " + n)
    return root


def test_same_year_picks_latest_earlier_version(tmp_path):
    r = _schema_repo(tmp_path, ["Return2290TY2026V1_0.cs", "Return2290TY2025V1_0.cs", "Return2290TY2025V2_0.cs",
                                "Return2290TY2025V3_0.cs"])
    got = versions.resolve(r, "2290", 2026, "1.3", "same_year")      # the user's example: TY2026 v1.0 -> v1.3
    assert got["PREVSCHEMAVER"] == "1.0" and got["PREVNS"] == "ExpressExcise.Efile.BO.IRS2290Schema2026V1_0"
    assert got["PREVFILE"].endswith("Return2290TY2026V1_0.cs")
    assert versions.resolve(r, "2290", 2025, "2.5", "same_year")["PREVVER"] == "V2_0"   # not V3_0, which is later
    assert versions.resolve(r, "2290", 2025, "V4_0", "same_year")["PREVVER"] == "V3_0"


def test_same_year_errors(tmp_path):
    r = _schema_repo(tmp_path, ["Return2290TY2026V1_0.cs"])
    with pytest.raises(versions.VersionError, match="already exists"):
        versions.resolve(r, "2290", 2026, "1.0", "same_year")
    with pytest.raises(versions.VersionError, match="No earlier TY2027"):
        versions.resolve(r, "2290", 2027, "1.0", "same_year")
    with pytest.raises(versions.VersionError, match="Option 2"):
        versions.resolve(r, "2290", 2027, "1.0", "same_year")


def test_prior_year_mode_for_new_tax_year(tmp_path):
    r = _schema_repo(tmp_path, ["Return2290TY2026V1_0.cs", "Return2290TY2026V1_3.cs"])
    got = versions.resolve(r, "2290", 2027, "1.0", "prior_year")
    assert got["PREVTY"] == "2026" and got["PREVVER"] == "V1_3"


def test_option1_builds_on_previous_version_and_records_it(tmp_path, monkeypatch):
    repo, rec = _setup(tmp_path, monkeypatch)
    _schema_repo(repo, ["Return2290TY2026V1_0.cs"])
    for c in (["add", "-A"], ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "add 2026 v1.0"]):
        subprocess.run(["git", *c], cwd=repo, check=True)
    rec.option, rec.tax_year, rec.schema_version, rec.reference_commit_ids = RunOption.SCHEMA_RULES, 2026, "1.3", []
    seen = {}

    from app.services.executors import ExecResult
    class Quiet(FakeAgent):
        def run(self, prompt, cwd, tools, extra_dirs=None):
            seen.setdefault("prompts", []).append(prompt)
            return ExecResult(True, "done")

    out = orchestrator.execute(rec, lambda r: None, Quiet("ok"))
    assert out.branch == "schema-businessrule-changes-form2290-1.3"
    assert any("Building on the previous version of the same tax year: ExpressExcise.Efile.BO/IRSSchema/Return2290TY2026V1_0.cs" in n
               for n in out.notes)
    assert len(out.reference_commit_ids) == 1                     # the commit that introduced v1.0 was added as the pattern
    joined = "\n".join(seen["prompts"])
    assert "IRS2290Schema2026V1_0" in joined and "{PREVNS}" not in joined and "{PREVFILE}" not in joined


def test_option1_fails_when_version_already_exists(tmp_path, monkeypatch):
    repo, rec = _setup(tmp_path, monkeypatch)
    _schema_repo(repo, ["Return2290TY2026V1_0.cs"])
    subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "x"], cwd=repo, check=True)
    rec.option, rec.tax_year, rec.schema_version, rec.reference_commit_ids = RunOption.SCHEMA_RULES, 2026, "1.0", []
    agent = FakeAgent("ok")
    out = orchestrator.execute(rec, lambda r: None, agent)
    assert out.status == RunStatus.FAILED and "already exists" in out.notes[-1] and agent.calls == 0
