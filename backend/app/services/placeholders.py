import re

from app.models.schemas import ChangeRecord


class PlaceholderError(ValueError):
    pass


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
        "VER": "V1_0",
    }


def render(text: str, ctx: dict[str, str]) -> str:
    return re.sub(r"\{([A-Za-z+\-]+)\}", lambda m: ctx.get(m.group(1), m.group(0)), text)
