from fastapi.testclient import TestClient

from app.core.config import settings
from app.main import app

client = TestClient(app)


def test_health():
    assert client.get("/api/health").json() == {"status": "ok"}


def test_options():
    assert len(client.get("/api/options").json()) == 3


def test_option3_pulls_from_registry(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    r = client.post("/api/runs", json={"option": 3, "form": "2290", "tax_year": 2026})
    assert r.status_code == 201
    assert len(r.json()["reference_commit_ids"]) == 5


def test_missing_inputs_stop_run(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    r = client.post("/api/runs", json={"option": 2, "form": "2290", "tax_year": 2027})
    assert r.status_code == 422
