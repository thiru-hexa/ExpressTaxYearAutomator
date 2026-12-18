"""Vetted helper for the schema step: normalises an xsd.exe-generated C# class the way the team does by hand.

The agent decides WHICH fields to convert (by comparing with last year's file); this tool only performs the
mechanical edits, so the agent never needs permission to run its own scripts. Standard library only.

  inspect:   normalize_schema.py inspect  --input RAW.cs
  normalize: normalize_schema.py normalize --input RAW.cs --output OUT.cs --namespace NS
                 [--list-fields A,B] [--string-fields C,D]

--list-fields    property names whose array type T[] becomes List<T> (property and backing field).
                 A jagged array T[][] (xsd.exe output for an element wrapper with a repeating child, e.g.
                 SuspendedVINInfo) also becomes a flat List<T>, as in the team's schema files; its
                 XmlArrayItem attributes are kept unchanged.
--string-fields  property names whose System.DateTime type becomes string (property and backing field)
Properties are matched by name inside any class; every match is converted and reported.
"""
import argparse
import re
import sys
from pathlib import Path

ARRAY_PROP = re.compile(r"^(\s*)public ([\w.]+)((?:\[\])+) (\w+)\s*(\{?)\s*$")
DATE_PROP = re.compile(r"^(\s*)public System\.DateTime (\w+)\s*(\{?)\s*$")


def backing(name: str) -> str:
    return name[0].lower() + name[1:] + "Field"


def inspect(text: str) -> None:
    cls = "?"
    for line in text.splitlines():
        m = re.match(r"\s*public (?:partial )?(?:class|enum) (\w+)", line)
        if m:
            cls = m.group(1)
        a = ARRAY_PROP.match(line)
        if a:
            jagged = " (jagged, becomes a flat List)" if a.group(3) == "[][]" else ""
            print(f"array   {cls}.{a.group(4)}  {a.group(2)}{a.group(3)}{jagged}")
        d = DATE_PROP.match(line)
        if d:
            print(f"date    {cls}.{d.group(2)}  System.DateTime")


def convert(text: str, list_fields: set[str], string_fields: set[str]) -> tuple[str, list[str]]:
    report = []
    out = []
    for line in text.splitlines():
        a = ARRAY_PROP.match(line)
        if a and a.group(4) in list_fields:
            line = f"{a.group(1)}public List<{a.group(2)}> {a.group(4)}{(' ' + a.group(5)) if a.group(5) else ''}"
            report.append(f"List<{a.group(2)}> {a.group(4)}" + (" (from jagged array)" if a.group(3) == "[][]" else ""))
        d = DATE_PROP.match(line)
        if d and d.group(2) in string_fields:
            line = f"{d.group(1)}public string {d.group(2)}{(' ' + d.group(3)) if d.group(3) else ''}"
            report.append(f"string {d.group(2)}")
        out.append(line)
    text = "\n".join(out)
    for name in list_fields:
        text = re.sub(rf"private ([\w.]+)(?:\[\])+ {backing(name)};", rf"private List<\1> {backing(name)};", text)
    for name in string_fields:
        text = re.sub(rf"private System\.DateTime {backing(name)};", f"private string {backing(name)};", text)
    return text, report


def wrap_namespace(text: str, namespace: str) -> str:
    lines = text.splitlines()
    first = next((i for i, l in enumerate(lines) if l.startswith("using ")), None)
    if first is None:
        raise SystemExit("raw file has no using lines; is this xsd.exe output?")
    header = [l for l in lines[:first]]
    body = [l for l in lines[first:] if l.strip() != "using System.Xml.Serialization;"]
    body = [("    " + l) if l.strip() else l for l in body]
    return "\n".join(header + [f"namespace {namespace}", "{", "", "    using System.Collections.Generic;",
                               "    using System.Xml.Serialization;"] + body + ["}", ""])


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["inspect", "normalize"])
    ap.add_argument("--input", required=True)
    ap.add_argument("--output")
    ap.add_argument("--namespace")
    ap.add_argument("--list-fields", default="")
    ap.add_argument("--string-fields", default="")
    a = ap.parse_args()
    raw = Path(a.input).read_text(encoding="utf-8-sig")
    if a.mode == "inspect":
        inspect(raw)
        return 0
    if not (a.output and a.namespace):
        ap.error("normalize needs --output and --namespace")
    lf = {x.strip() for x in a.list_fields.split(",") if x.strip()}
    sf = {x.strip() for x in a.string_fields.split(",") if x.strip()}
    text, report = convert(raw, lf, sf)
    done = {r.split()[1] for r in report}
    missing = [n for n in lf | sf if n not in done]
    text = wrap_namespace(text, a.namespace)
    Path(a.output).parent.mkdir(parents=True, exist_ok=True)
    Path(a.output).write_text(text, encoding="utf-8-sig", newline="\r\n")
    print(f"wrote {a.output}: {len(report)} conversions")
    for r in report:
        print("  " + r)
    if missing:
        print("NOT FOUND (check spelling): " + ", ".join(sorted(missing)))
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
