import yaml

from app.core.config import settings


def lookup_commits(form: str, change_type: str, tax_year: int) -> list[str]:
    """Return reference commit IDs mapped for form/change type/tax year."""
    if not settings.registry_file.exists():
        return []
    data = yaml.safe_load(settings.registry_file.read_text(encoding="utf-8")) or {}
    entries = data.get("entries", [])
    for e in entries:
        if e["form"] == form and e["change_type"] == change_type and e["tax_year"] == tax_year:
            return list(e["commit_ids"])
    return []
