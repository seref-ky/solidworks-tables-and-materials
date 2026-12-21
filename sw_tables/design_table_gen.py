"""SolidWorks Design Table generator.

Reads a clean parameter-family table (CSV, JSON or YAML) and compiles it into a
Design Table workbook (``.xlsx``) or ``.csv`` using SolidWorks header syntax:

* row 1  - title: ``Design Table for: <PartName>``
* row 2  - keywords / dimension names (``$CONFIGURATION``, ``$PARTNUMBER``,
  ``$DESCRIPTION``, ``D1@Sketch1``, ``$STATE@Cut-Extrude1``,
  ``$PRP@Material``, ``$PRP@Revision``, ``$USER_NOTES`` ...)
* row 3+ - one row per configuration

Input headers may use friendly aliases (``configuration``, ``part_number``,
``description``, ``material``, ``revision``, ``notes``) or SolidWorks syntax
directly.  Any other column must be a ``Name@Feature`` dimension (numeric) or a
``$STATE@Feature`` / ``$PRP@Property`` keyword.
"""

from __future__ import annotations

import csv
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Sequence

ILLEGAL_CONFIG_CHARS = ("@", "/", "\\")
TITLE_PREFIX = "Design Table for: "

CONFIG, PARTNUMBER, DESCRIPTION = "$CONFIGURATION", "$PARTNUMBER", "$DESCRIPTION"
PRP_MATERIAL, PRP_REVISION, USER_NOTES = "$PRP@Material", "$PRP@Revision", "$USER_NOTES"

#: friendly input header (lower case) -> SolidWorks keyword
ALIASES = {
    "configuration": CONFIG, "config": CONFIG, "configuration name": CONFIG, "$configuration": CONFIG,
    "part_number": PARTNUMBER, "partnumber": PARTNUMBER, "part number": PARTNUMBER, "$partnumber": PARTNUMBER,
    "description": DESCRIPTION, "$description": DESCRIPTION,
    "material": PRP_MATERIAL, "revision": PRP_REVISION,
    "notes": USER_NOTES, "user_notes": USER_NOTES, "$user_notes": USER_NOTES,
}
#: bare ``$KEYWORD`` (no ``@``) that SolidWorks accepts
BARE_KEYWORDS = {CONFIG, PARTNUMBER, DESCRIPTION, USER_NOTES, "$COMMENT", "$PARENT"}
#: ``$KEYWORD@name`` forms
AT_KEYWORDS = {"$STATE", "$PRP"}

STATE_VALUES = {"S": "S", "SUPPRESSED": "S", "U": "U", "UNSUPPRESSED": "U"}
_DIMENSION = re.compile(r"^[^@$\s][^@]*@[^@]+$")


class DesignTableError(ValueError):
    """Raised with every problem found, not just the first."""

    def __init__(self, errors: Sequence[str]):
        self.errors = list(errors)
        super().__init__("; ".join(self.errors))


@dataclass
class DesignTable:
    part_name: str
    header: list[str]
    rows: list[list[Any]]
    warnings: list[str] = field(default_factory=list)

    @property
    def title(self) -> str:
        return f"{TITLE_PREFIX}{self.part_name}"

    def as_grid(self) -> list[list[Any]]:
        width = len(self.header)
        title_row = [self.title] + [""] * (width - 1)
        return [title_row, list(self.header), *[list(r) for r in self.rows]]


# --------------------------------------------------------------------------- #
# loading
# --------------------------------------------------------------------------- #

def load_family(path: str | Path) -> tuple[str | None, list[dict[str, Any]]]:
    """Return ``(part_name or None, list of row dicts)`` from CSV / JSON / YAML."""
    source = Path(path)
    suffix = source.suffix.lower()
    if suffix == ".csv":
        with source.open(newline="", encoding="utf-8-sig") as handle:
            reader = csv.DictReader(handle)
            if reader.fieldnames is None:
                raise DesignTableError([f"{source.name}: empty CSV"])
            rows = [{(k or "").strip(): (v or "") for k, v in row.items()} for row in reader]
        return None, rows
    if suffix in (".json", ".yaml", ".yml"):
        text = source.read_text(encoding="utf-8-sig")
        if suffix == ".json":
            try:
                payload = json.loads(text)
            except json.JSONDecodeError as exc:
                raise DesignTableError([f"{source.name}: invalid JSON: {exc}"]) from exc
        else:
            try:
                import yaml  # optional dependency
            except ImportError as exc:  # pragma: no cover - depends on environment
                raise DesignTableError(["YAML input needs PyYAML (pip install pyyaml); use CSV or JSON instead"]) from exc
            payload = yaml.safe_load(text)
        part = None
        if isinstance(payload, dict):
            part = payload.get("part_name") or payload.get("part")
            payload = payload.get("configurations")
        if not isinstance(payload, list) or not all(isinstance(r, dict) for r in payload):
            raise DesignTableError([f"{source.name}: expected a list of configuration objects "
                                    "(or {'part_name': ..., 'configurations': [...]})"])
        return (str(part) if part else None), [dict(r) for r in payload]
    raise DesignTableError([f"unsupported input type {suffix!r}; use .csv, .json or .yaml"])


# --------------------------------------------------------------------------- #
# compiling
# --------------------------------------------------------------------------- #

def _canonical_header(raw: str) -> str | None:
    """Map one input header to SolidWorks syntax, or ``None`` when unknown."""
    name = raw.strip()
    alias = ALIASES.get(name.lower())
    if alias:
        return alias
    if name.startswith("$"):
        keyword, sep, rest = name.partition("@")
        keyword = keyword.upper()
        if sep:
            return f"{keyword}@{rest}" if keyword in AT_KEYWORDS and rest else None
        return keyword if keyword in BARE_KEYWORDS else None
    return name if _DIMENSION.match(name) else None


def _is_number(text: str) -> bool:
    try:
        float(text)
    except ValueError:
        return False
    return text.strip().lower() not in {"nan", "inf", "-inf", "+inf", "infinity", "-infinity"}


def _number(text: str) -> int | float:
    value = float(text)
    return int(value) if value.is_integer() else value


def compile_table(rows: Sequence[dict[str, Any]], part_name: str) -> DesignTable:
    """Validate a parameter family and return a :class:`DesignTable`."""
    errors: list[str] = []
    warnings: list[str] = []
    if not str(part_name).strip():
        errors.append("part name is empty")
    if not rows:
        raise DesignTableError(errors + ["no configurations given"])

    # ---- headers -------------------------------------------------------- #
    raw_headers: list[str] = []
    for row in rows:
        for key in row:
            if key not in raw_headers:
                raw_headers.append(key)
    mapping: dict[str, str] = {}
    seen_canon: dict[str, str] = {}
    for raw in raw_headers:
        canon = _canonical_header(raw)
        if canon is None:
            errors.append(
                f"unknown column {raw!r}: use configuration/part_number/description/material/revision/notes, "
                "a Name@Feature dimension, $STATE@Feature or $PRP@Property"
            )
            continue
        if canon in seen_canon:
            errors.append(f"duplicate column: {raw!r} and {seen_canon[canon]!r} both map to {canon}")
            continue
        seen_canon[canon] = raw
        mapping[raw] = canon
    if CONFIG not in seen_canon:
        errors.append("missing configuration-name column ('configuration' / '$CONFIGURATION')")
    if PARTNUMBER not in seen_canon:
        errors.append("missing $PARTNUMBER column ('part_number' / '$PARTNUMBER')")

    # ---- column order --------------------------------------------------- #
    front = [CONFIG, PARTNUMBER, DESCRIPTION]
    back = [PRP_MATERIAL, PRP_REVISION, USER_NOTES]
    middle = [c for c in seen_canon if c not in front and c not in back]
    dimensions = [c for c in middle if not c.startswith("$")]
    others = [c for c in middle if c.startswith("$")]
    ordered = [c for c in front if c in seen_canon] + dimensions + others + [c for c in back if c in seen_canon]

    # ---- rows ----------------------------------------------------------- #
    out_rows: list[list[Any]] = []
    names: dict[str, int] = {}
    part_numbers: dict[str, int] = {}
    for index, row in enumerate(rows, start=1):
        cells = {mapping[k]: ("" if v is None else str(v).strip()) for k, v in row.items() if k in mapping}
        label = f"row {index}"
        config = cells.get(CONFIG, "")
        if not config:
            errors.append(f"{label}: empty configuration name")
        else:
            label = f"configuration {config!r}"
            bad = [c for c in ILLEGAL_CONFIG_CHARS if c in config]
            if bad:
                errors.append(f"{label}: illegal character(s) {' '.join(bad)} in configuration name")
            if config != config.strip() or config in {".", ".."}:
                errors.append(f"{label}: invalid configuration name")
            key = config.casefold()
            if key in names:
                errors.append(f"{label}: duplicate configuration name (also row {names[key]}; names compare case-insensitively)")
            names.setdefault(key, index)
        part_number = cells.get(PARTNUMBER, "")
        if not part_number:
            errors.append(f"{label}: empty $PARTNUMBER")
        else:
            if part_number.casefold() in part_numbers:
                warnings.append(f"{label}: $PARTNUMBER {part_number!r} repeats row {part_numbers[part_number.casefold()]}")
            part_numbers.setdefault(part_number.casefold(), index)

        out: list[Any] = []
        for canon in ordered:
            value = cells.get(canon, "")
            if canon.startswith("$STATE@"):
                state = STATE_VALUES.get(value.upper())
                if state is None:
                    errors.append(f"{label}: {canon} must be S/U or SUPPRESSED/UNSUPPRESSED, got {value!r}")
                value = state or value
            elif not canon.startswith("$"):
                if not _is_number(value):
                    errors.append(f"{label}: dimension {canon} must be a number, got {value!r}")
                else:
                    value = _number(value)
            out.append(value)
        out_rows.append(out)

    if errors:
        raise DesignTableError(errors)
    return DesignTable(part_name=str(part_name).strip(), header=ordered, rows=out_rows, warnings=warnings)


def compile_file(path: str | Path, part_name: str | None = None) -> DesignTable:
    """Load ``path`` and compile it; the part name falls back to the file stem."""
    declared, rows = load_family(path)
    name = part_name or declared or Path(path).stem.replace("_family", "").replace("_", " ").strip() or "Part"
    return compile_table(rows, name)


# --------------------------------------------------------------------------- #
# writers
# --------------------------------------------------------------------------- #

def write_xlsx(table: DesignTable, path: str | Path) -> Path:
    """Write the Design Table workbook (sheet ``DesignTable``)."""
    from openpyxl import Workbook
    from openpyxl.styles import Font
    from openpyxl.utils import get_column_letter

    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "DesignTable"
    for row in table.as_grid():
        sheet.append(row)
    sheet["A1"].font = Font(bold=True)
    for cell in sheet[2]:
        cell.font = Font(bold=True)
    sheet.freeze_panes = "B3"
    for column, header in enumerate(table.header, start=1):
        widest = max([len(str(header))] + [len(str(r[column - 1])) for r in table.rows])
        sheet.column_dimensions[get_column_letter(column)].width = min(max(widest + 2, 10), 48)
    workbook.properties.creator = "sw_tables"
    workbook.properties.title = table.title
    workbook.save(target)
    return target


def write_csv(table: DesignTable, path: str | Path) -> Path:
    """Write the same grid as UTF-8 (with BOM, so Excel opens it correctly) CSV."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("w", newline="", encoding="utf-8-sig") as handle:
        csv.writer(handle).writerows(table.as_grid())
    return target


def write_table(table: DesignTable, path: str | Path) -> Path:
    """Dispatch on the output suffix (``.xlsx`` or ``.csv``)."""
    suffix = Path(path).suffix.lower()
    if suffix == ".xlsx":
        return write_xlsx(table, path)
    if suffix == ".csv":
        return write_csv(table, path)
    raise DesignTableError([f"unsupported output type {suffix!r}; use .xlsx or .csv"])
