"""Sheet-metal gauge table and bend allowance table generator.

For each material family the module builds a thickness series with a bend
radius and K-factor per thickness, then computes, for every bend angle
(deflection angle, 0 deg = flat):

    BA = theta * (R + K * t)                       bend allowance, theta in rad
    BD = 2 * (R + t) * tan(theta / 2) - BA         bend deduction

For a 90 deg bend this reduces to ``BA = (pi/2)(R + K t)`` and
``BD = 2 (R + t) - BA``.

The radius and K-factor choices are common shop starting values (see
``RADIUS_NOTE`` / ``K_NOTE``), not guaranteed process data: calibrate them with
test bends on your own press brake, tooling and material lot.
"""

from __future__ import annotations

import csv
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Sequence

ANGLES_DEG: tuple[int, ...] = (30, 45, 60, 90, 120, 135)
ROUND_DIGITS = 4

RADIUS_NOTE = (
    "Inside bend radius is a typical air-bending starting value expressed as R/t "
    "(steel and stainless about 1.0-2.0 t, aluminium 5052-H32 about 1.5-3.0 t). "
    "EN AW-6061-T6 is far less ductile and normally needs R >= 3-4 t (or a softer temper) "
    "to avoid cracking."
)
K_NOTE = (
    "K-factor follows the common shop rule of thumb by R/t bucket: below 2 t -> 0.33, "
    "2 t to below 4 t -> 0.40, 4 t and above -> 0.50 (harder stainless starts higher). "
    "Starting values only; the real K depends on tooling, die width, grain direction and lot."
)


@dataclass(frozen=True)
class MaterialSpec:
    key: str
    label: str
    standard_note: str
    thicknesses_mm: tuple[float, ...]
    radius_ratio: Callable[[float], float]   # thickness -> R/t
    k_buckets: tuple[tuple[float, float], ...]  # (upper R/t bound exclusive, K)

    def k_factor(self, ratio: float) -> float:
        for bound, k in self.k_buckets:
            if ratio < bound:
                return k
        return self.k_buckets[-1][1]


@dataclass(frozen=True)
class GaugeRow:
    gauge: str
    thickness_mm: float
    radius_mm: float
    ratio: float
    k_factor: float

    def allowance(self, angle_deg: float) -> float:
        return bend_allowance(angle_deg, self.radius_mm, self.k_factor, self.thickness_mm)

    def deduction(self, angle_deg: float) -> float:
        return bend_deduction(angle_deg, self.radius_mm, self.k_factor, self.thickness_mm)


SPECS: dict[str, MaterialSpec] = {
    "steel": MaterialSpec(
        key="steel",
        label="Steel DC01 (DIN EN 10130)",
        standard_note=(
            "DIN EN 10130 covers cold-rolled low-carbon flat steel up to 3.0 mm. Gauges above 3.0 mm "
            "(4.0 to 6.0 mm) are typical hot-rolled sheet stock (EN 10111 / EN 10051 family) and are "
            "listed for convenience, outside the scope of EN 10130."
        ),
        thicknesses_mm=(0.8, 1.0, 1.25, 1.5, 2.0, 2.5, 3.0, 4.0, 5.0, 6.0),
        radius_ratio=lambda t: 1.0 if t <= 3.0 else 1.5,
        k_buckets=((2.0, 0.33), (4.0, 0.40), (math.inf, 0.50)),
    ),
    "stainless304": MaterialSpec(
        key="stainless304",
        label="Stainless AISI 304 (1.4301, EN 10088-2)",
        standard_note="Solution-annealed austenitic sheet/plate; work-hardens, so springback is larger than for mild steel.",
        thicknesses_mm=(0.8, 1.0, 1.2, 1.5, 2.0, 2.5, 3.0, 4.0, 5.0),
        radius_ratio=lambda t: 1.5 if t <= 3.0 else 2.0,
        k_buckets=((2.0, 0.38), (4.0, 0.43), (math.inf, 0.50)),
    ),
    "aluminum": MaterialSpec(
        key="aluminum",
        label="Aluminium EN AW-5052 / 6061",
        standard_note=(
            "Radii and K-factors are set for EN AW-5052-H32 (good formability). "
            "EN AW-6061-T6 needs larger radii (see note) and is often bent in the O or T4 temper."
        ),
        thicknesses_mm=(1.0, 1.5, 2.0, 2.5, 3.0, 4.0, 5.0, 6.0),
        radius_ratio=lambda t: 1.5 if t <= 2.0 else (2.0 if t <= 4.0 else 3.0),
        k_buckets=((2.0, 0.33), (4.0, 0.40), (math.inf, 0.50)),
    ),
}


def bend_allowance(angle_deg: float, radius: float, k_factor: float, thickness: float) -> float:
    """Arc length of the neutral axis through the bend, ``theta * (R + K t)``."""
    return math.radians(angle_deg) * (radius + k_factor * thickness)


def bend_deduction(angle_deg: float, radius: float, k_factor: float, thickness: float) -> float:
    """Bend deduction ``2 (R + t) tan(theta/2) - BA`` (two outside setbacks minus BA)."""
    if not 0 < angle_deg < 180:
        raise ValueError("bend angle must be between 0 and 180 degrees (exclusive)")
    outside_setback = (radius + thickness) * math.tan(math.radians(angle_deg) / 2.0)
    return 2.0 * outside_setback - bend_allowance(angle_deg, radius, k_factor, thickness)


def build_rows(spec: MaterialSpec) -> list[GaugeRow]:
    rows = []
    for thickness in spec.thicknesses_mm:
        ratio = spec.radius_ratio(thickness)
        rows.append(
            GaugeRow(
                gauge=f"T{thickness:g}",
                thickness_mm=thickness,
                radius_mm=round(ratio * thickness, 3),
                ratio=ratio,
                k_factor=spec.k_factor(ratio),
            )
        )
    return rows


def resolve(material: str) -> list[MaterialSpec]:
    """``'all'`` or one key from :data:`SPECS`."""
    if material == "all":
        return list(SPECS.values())
    if material not in SPECS:
        raise KeyError(f"unknown material {material!r}; choose from {', '.join(SPECS)} or 'all'")
    return [SPECS[material]]


# --------------------------------------------------------------------------- #
# writers
# --------------------------------------------------------------------------- #

def _r(value: float) -> float:
    return round(value, ROUND_DIGITS)


def write_xlsx(spec: MaterialSpec, path: str | Path, angles: Sequence[int] = ANGLES_DEG) -> Path:
    """Workbook with sheets ``Gauge Table``, ``Bend Allowance`` and ``Notes``."""
    from openpyxl import Workbook
    from openpyxl.styles import Font
    from openpyxl.utils import get_column_letter

    rows = build_rows(spec)
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    workbook = Workbook()

    gauge = workbook.active
    gauge.title = "Gauge Table"
    gauge.append([f"Sheet Metal Gauge Table: {spec.label}"])
    gauge.append(["Gauge", "Thickness (mm)", "Inside Bend Radius (mm)", "R/t", "K-Factor"])
    for row in rows:
        gauge.append([row.gauge, row.thickness_mm, row.radius_mm, row.ratio, row.k_factor])

    bend = workbook.create_sheet("Bend Allowance")
    bend.append([f"Bend allowance (BA) and bend deduction (BD), mm: {spec.label}"])
    header = ["Gauge", "Thickness (mm)", "Inside Bend Radius (mm)", "K-Factor"]
    header += [f"BA {a} deg" for a in angles] + [f"BD {a} deg" for a in angles]
    bend.append(header)
    for row in rows:
        bend.append(
            [row.gauge, row.thickness_mm, row.radius_mm, row.k_factor]
            + [_r(row.allowance(a)) for a in angles]
            + [_r(row.deduction(a)) for a in angles]
        )

    notes = workbook.create_sheet("Notes")
    for line in (
        f"Material: {spec.label}",
        spec.standard_note,
        "BA = theta * (R + K*t), theta in radians (deflection angle: 0 deg = flat, 90 deg = right-angle bend).",
        "BD = 2*(R + t)*tan(theta/2) - BA.  For 90 deg: BA = (pi/2)*(R + K*t), BD = 2*(R + t) - BA.",
        RADIUS_NOTE,
        K_NOTE,
        "Generated offline; the layout was not imported into a live SolidWorks session by this project's tests.",
    ):
        notes.append([line])

    for sheet in (gauge, bend, notes):
        sheet["A1"].font = Font(bold=True)
    for sheet in (gauge, bend):
        for cell in sheet[2]:
            cell.font = Font(bold=True)
        for column in range(1, sheet.max_column + 1):
            sheet.column_dimensions[get_column_letter(column)].width = 22 if column > 1 else 12
    notes.column_dimensions["A"].width = 120
    workbook.properties.creator = "sw_tables"
    workbook.properties.title = f"Sheet metal gauge table - {spec.label}"
    workbook.save(target)
    return target


def write_bend_txt(spec: MaterialSpec, path: str | Path, angles: Sequence[int] = ANGLES_DEG) -> Path:
    """Tab-delimited, ASCII, long-format bend table (one row per thickness and angle)."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("w", newline="", encoding="ascii") as handle:
        writer = csv.writer(handle, delimiter="\t", lineterminator="\n")
        writer.writerow(["Material", "Thickness_mm", "InsideRadius_mm", "KFactor", "Angle_deg",
                         "BendAllowance_mm", "BendDeduction_mm"])
        for row in build_rows(spec):
            for angle in angles:
                writer.writerow([
                    spec.key, f"{row.thickness_mm:g}", f"{row.radius_mm:g}", f"{row.k_factor:g}",
                    angle, f"{row.allowance(angle):.{ROUND_DIGITS}f}", f"{row.deduction(angle):.{ROUND_DIGITS}f}",
                ])
    return target


def write_all(spec: MaterialSpec, outdir: str | Path) -> tuple[Path, Path]:
    """Write ``<key>_sheetmetal_gauge_table.xlsx`` and ``<key>_kfactor_bend_table.txt``."""
    out = Path(outdir)
    return (
        write_xlsx(spec, out / f"{spec.key}_sheetmetal_gauge_table.xlsx"),
        write_bend_txt(spec, out / f"{spec.key}_kfactor_bend_table.txt"),
    )
