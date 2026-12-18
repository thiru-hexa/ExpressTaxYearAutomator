import pytest

from app.core.config import settings


@pytest.fixture(autouse=True)
def never_clone_from_github(monkeypatch):
    """Tests must not hit the network: an accidental clone fails fast instead of downloading ~1.4 GB."""
    monkeypatch.setattr(settings, "repo_url", "file:///nonexistent/never-clone-in-tests")
