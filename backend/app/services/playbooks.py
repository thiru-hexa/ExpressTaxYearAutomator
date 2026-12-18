import yaml

from app.core.config import settings
from app.models.schemas import RunOption

_FILES = {
    RunOption.SCHEMA_RULES: "option1_schema_rules.yaml",
    RunOption.PREFILE: "option2_prefile.yaml",
    RunOption.TAX_YEAR: "option3_tax_year.yaml",
}


def load_playbook(option: RunOption) -> dict:
    path = settings.playbooks_dir / _FILES[option]
    with path.open(encoding="utf-8") as f:
        return yaml.safe_load(f)
