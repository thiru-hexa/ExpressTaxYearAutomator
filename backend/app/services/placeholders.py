import re

from app.models.schemas import ChangeRecord


class PlaceholderError(ValueError):
    pass


def class_version(v: str | None) -> str:
    """'1.0', 'v1_0' or 'V1.0' -> 'V1_0' (suffix used in the generated schema class name)."""
    if not v:
        return "V1_0"
    return "V" + re.sub(r"[._]", "_", v.strip().lstrip("vV"))


def branch_version(v: str | None) -> str:
    """Schema version as it appears in branch names: '1.0' stays '1.0'; 'V1_0' becomes '1_0'."""
    return v.strip().lstrip("vV") if v else "unknown"


def context(rec: ChangeRecord) -> dict[str, str]:
    if rec.tax_year is None:
        raise PlaceholderError("tax_year is required to execute a playbook (needed to resolve {YYYY})")
    y = rec.tax_year
    return {
        "YYYY": str(y),
        "PYYY": str(y - 1),
        "YY+1": str(y + 1),
        "YY-YY+1": f"{str(y)[2:]}-{str(y + 1)[2:]}",
        "FORM": rec.form.value,
        "VER": class_version(rec.schema_version),
        "SCHEMAVER": branch_version(rec.schema_version),
    }


def render(text: str, ctx: dict[str, str]) -> str:
    return re.sub(r"\{([A-Za-z+\-]+)\}", lambda m: ctx.get(m.group(1), m.group(0)), text)
