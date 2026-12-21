"""Custom material library (``*.sldmat``) generator and validator.

The generator reads a JSON catalog (``data/engineering_materials.json``), converts
every value to SI and writes a UTF-8 XML file using the
``<mstns:materials version="2008.03">`` layout that SolidWorks material
databases use:

    materials > classification > material > physicalproperties > EX, NUXY, ...

Shear modulus is derived (``GXY = EX / (2 (1 + NUXY))``) so each isotropic
material is internally consistent.

The output is validated structurally and numerically offline.  It has not been
imported into a live SolidWorks session by this project's tests.
"""

from __future__ import annotations

import json
import math
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Mapping
from xml.sax.saxutils import quoteattr

SLDMAT_NS = "http://www.solidworks.com/sldmaterials"
MSDATA_NS = "urn:schemas-microsoft-com:xml-msdata"
XSI_NS = "http://www.w3.org/2001/XMLSchema-instance"
SLDMAT_VERSION = "2008.03"

#: property tag -> (display name, SI unit)
PROPERTIES: dict[str, tuple[str, str]] = {
    "EX": ("Elastic modulus", "Pa"),
    "NUXY": ("Poisson's ratio", "-"),
    "GXY": ("Shear modulus", "Pa"),
    "DENS": ("Mass density", "kg/m^3"),
    "SIGXT": ("Tensile strength", "Pa"),
    "SIGYLD": ("Yield strength", "Pa"),
    "KX": ("Thermal conductivity", "W/(m*K)"),
    "C": ("Specific heat", "J/(kg*K)"),
    "ALPX": ("Thermal expansion coefficient", "1/K"),
}
REQUIRED_PROPERTIES = tuple(PROPERTIES)

#: relative tolerance for GXY ~ EX / (2 (1 + NUXY))
SHEAR_RELATIVE_TOLERANCE = 0.01

DEFAULT_CATALOG = Path(__file__).resolve().parent.parent / "data" / "engineering_materials.json"


class CatalogError(ValueError):
    """The material catalog is malformed or contains implausible values."""


@dataclass(frozen=True)
class Material:
    """One catalog entry in catalog units; use :meth:`si_properties` for SI."""

    id: str
    classification: str
    name: str
    description: str
    standard: str
    condition: str
    E_GPa: float
    nu: float
    rho_kg_m3: float
    tensile_MPa: float
    yield_MPa: float
    k_W_mK: float
    cp_J_kgK: float
    alpha_1e6_per_K: float
    strength_basis: str
    physical_basis: str
    source: str

    def si_properties(self) -> dict[str, float]:
        young = self.E_GPa * 1e9
        return {
            "EX": young,
            "NUXY": self.nu,
            "GXY": young / (2.0 * (1.0 + self.nu)),
            "DENS": float(self.rho_kg_m3),
            "SIGXT": self.tensile_MPa * 1e6,
            "SIGYLD": self.yield_MPa * 1e6,
            "KX": float(self.k_W_mK),
            "C": float(self.cp_J_kgK),
            "ALPX": self.alpha_1e6_per_K * 1e-6,
        }

    @property
    def property_source(self) -> str:
        return f"{self.standard}; strength: {self.strength_basis}; physical: {self.physical_basis}"

    @property
    def full_description(self) -> str:
        return f"{self.description} [{self.condition}]"


# --------------------------------------------------------------------------- #
# physical plausibility (shared by catalog loader and .sldmat validator)
# --------------------------------------------------------------------------- #

def check_si_properties(label: str, props: Mapping[str, float]) -> list[str]:
    """Return human readable problems for one material's SI property set."""
    problems: list[str] = []
    for tag in REQUIRED_PROPERTIES:
        if tag not in props:
            problems.append(f"{label}: missing property {tag}")
    if problems:
        return problems
    for tag, value in props.items():
        if not isinstance(value, (int, float)) or isinstance(value, bool) or not math.isfinite(value):
            problems.append(f"{label}: {tag} is not a finite number ({value!r})")
    if problems:
        return problems

    ex, nu, gxy = props["EX"], props["NUXY"], props["GXY"]
    if ex <= 0:
        problems.append(f"{label}: EX must be positive (got {ex:g} Pa)")
    elif not 1e6 <= ex <= 1e13:
        problems.append(f"{label}: EX = {ex:g} Pa is outside the plausible 1e6..1e13 Pa range (unit mix-up?)")
    if not 0.0 < nu < 0.5:
        problems.append(f"{label}: NUXY must satisfy 0 < nu < 0.5 for an isotropic solid (got {nu:g})")
    if props["DENS"] <= 500:
        problems.append(f"{label}: DENS must be > 500 kg/m^3 (got {props['DENS']:g})")
    elif props["DENS"] > 25000:
        problems.append(f"{label}: DENS = {props['DENS']:g} kg/m^3 is implausibly high")
    if props["SIGXT"] <= 0:
        problems.append(f"{label}: SIGXT must be positive")
    if props["SIGYLD"] <= 0:
        problems.append(f"{label}: SIGYLD must be positive")
    elif props["SIGYLD"] > props["SIGXT"] * (1 + 1e-9):
        problems.append(f"{label}: SIGYLD ({props['SIGYLD']:g}) exceeds SIGXT ({props['SIGXT']:g})")
    if props["KX"] <= 0:
        problems.append(f"{label}: KX must be positive")
    if props["C"] <= 0:
        problems.append(f"{label}: C must be positive")
    if not 0 < props["ALPX"] < 1e-3:
        problems.append(f"{label}: ALPX = {props['ALPX']:g} 1/K is outside 0..1e-3 (unit mix-up?)")
    if 0.0 < nu < 0.5 and ex > 0:
        expected = ex / (2.0 * (1.0 + nu))
        if gxy <= 0 or abs(gxy - expected) > SHEAR_RELATIVE_TOLERANCE * expected:
            problems.append(
                f"{label}: GXY = {gxy:g} Pa is inconsistent with EX/(2(1+NUXY)) = {expected:g} Pa "
                f"(tolerance {SHEAR_RELATIVE_TOLERANCE:.0%})"
            )
    return problems


# --------------------------------------------------------------------------- #
# catalog
# --------------------------------------------------------------------------- #

def load_catalog(path: str | Path | None = None) -> list[Material]:
    """Load and sanity-check the JSON catalog."""
    source = Path(path) if path else DEFAULT_CATALOG
    try:
        raw = json.loads(source.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise CatalogError(f"cannot read catalog {source.name}: {exc}") from exc
    entries = raw.get("materials") if isinstance(raw, dict) else None
    if not isinstance(entries, list) or not entries:
        raise CatalogError("catalog must be an object with a non-empty 'materials' list")

    materials: list[Material] = []
    problems: list[str] = []
    seen: set[str] = set()
    fields = Material.__dataclass_fields__
    for index, entry in enumerate(entries):
        missing = [key for key in fields if key not in entry]
        if missing:
            problems.append(f"entry {index}: missing keys {missing}")
            continue
        material = Material(**{key: entry[key] for key in fields})
        if material.name.casefold() in seen:
            problems.append(f"duplicate material name {material.name!r}")
        seen.add(material.name.casefold())
        problems.extend(check_si_properties(material.name, material.si_properties()))
        materials.append(material)
    if problems:
        raise CatalogError("; ".join(problems))
    return materials


# --------------------------------------------------------------------------- #
# writer
# --------------------------------------------------------------------------- #

def _fmt(value: float) -> str:
    return f"{value:.9g}"


def build_sldmat(materials: Iterable[Material]) -> str:
    """Return the complete ``.sldmat`` document as text."""
    groups: dict[str, list[Material]] = {}
    for material in materials:
        groups.setdefault(material.classification, []).append(material)
    if not groups:
        raise CatalogError("no materials to write")

    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        f'<mstns:materials xmlns:mstns="{SLDMAT_NS}" xmlns:msdata="{MSDATA_NS}" '
        f'xmlns:xsi="{XSI_NS}" version="{SLDMAT_VERSION}">',
    ]
    for classification, members in groups.items():
        lines.append(f"  <classification name={quoteattr(classification)}>")
        for material in members:
            lines.append(
                "    <material"
                f" name={quoteattr(material.name)}"
                f" description={quoteattr(material.full_description)}"
                f" propertysource={quoteattr(material.property_source)}>"
            )
            lines.append("      <physicalproperties>")
            props = material.si_properties()
            for tag, (display, _unit) in PROPERTIES.items():
                lines.append(
                    f"        <{tag} displayname={quoteattr(display)} value=\"{_fmt(props[tag])}\"/>"
                )
            lines.append("      </physicalproperties>")
            lines.append("    </material>")
        lines.append("  </classification>")
    lines.append("</mstns:materials>")
    return "\n".join(lines) + "\n"


def write_sldmat(materials: Iterable[Material], path: str | Path) -> Path:
    """Write the library, validate what was written, return the path."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(build_sldmat(materials).encode("utf-8"))
    report = validate_sldmat(target)
    if not report.ok:
        raise CatalogError("generated file failed validation: " + "; ".join(report.errors))
    return target


# --------------------------------------------------------------------------- #
# validator
# --------------------------------------------------------------------------- #

@dataclass
class ValidationReport:
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    materials_checked: int = 0

    @property
    def ok(self) -> bool:
        return not self.errors


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def validate_sldmat(source: str | Path | bytes) -> ValidationReport:
    """Check well-formedness, structure and physical consistency of a ``.sldmat``.

    ``source`` may be a path, raw bytes, or an XML string.
    """
    report = ValidationReport()
    try:
        if isinstance(source, bytes):
            data = source
        elif isinstance(source, Path) or (isinstance(source, str) and not source.lstrip().startswith("<")):
            data = Path(source).read_bytes()
        else:
            data = source.encode("utf-8")
        root = ET.fromstring(data)
    except (OSError, ET.ParseError, UnicodeError) as exc:
        report.errors.append(f"not well-formed XML: {exc}")
        return report

    if root.tag != f"{{{SLDMAT_NS}}}materials":
        report.errors.append(f"root element must be {{{SLDMAT_NS}}}materials, found {root.tag}")
        return report
    if root.get("version") != SLDMAT_VERSION:
        report.errors.append(f"version attribute must be {SLDMAT_VERSION!r}, found {root.get('version')!r}")

    classifications = [child for child in root if _local(child.tag) == "classification"]
    if not classifications:
        report.errors.append("no <classification> element")
    seen: set[str] = set()
    for classification in classifications:
        if not classification.get("name"):
            report.errors.append("<classification> without a name")
        for material in classification:
            if _local(material.tag) != "material":
                report.errors.append(f"unexpected <{_local(material.tag)}> inside classification")
                continue
            name = material.get("name") or ""
            label = name or "<unnamed material>"
            if not name:
                report.errors.append("<material> without a name")
            elif name.casefold() in seen:
                report.errors.append(f"duplicate material name {name!r}")
            seen.add(name.casefold())
            for attr in ("description", "propertysource"):
                if attr not in material.attrib:
                    report.errors.append(f"{label}: missing attribute {attr!r}")
            blocks = [c for c in material if _local(c.tag) == "physicalproperties"]
            if len(blocks) != 1:
                report.errors.append(f"{label}: expected exactly one <physicalproperties>, found {len(blocks)}")
                continue
            props: dict[str, float] = {}
            for node in blocks[0]:
                tag = _local(node.tag)
                if tag not in PROPERTIES:
                    report.warnings.append(f"{label}: unknown property {tag}")
                    continue
                try:
                    props[tag] = float(node.get("value", ""))
                except ValueError:
                    report.errors.append(f"{label}: {tag} has non-numeric value {node.get('value')!r}")
            report.errors.extend(check_si_properties(label, props))
            report.materials_checked += 1
    if report.materials_checked == 0 and not report.errors:
        report.errors.append("no <material> elements found")
    return report

