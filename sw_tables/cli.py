"""Command-line interface: ``python -m sw_tables <command>``."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import __version__, design_table_gen, gauge_table_gen, sldmat_gen

EXAMPLES_DIR = Path(__file__).resolve().parent.parent / "examples"
EXAMPLE_MATERIALS = "engineering_materials_eu_iso.sldmat"
EXAMPLE_FAMILY = "flange_family.csv"
EXAMPLE_DESIGN_TABLE = "flange_design_table.xlsx"


def build_examples(outdir: Path = EXAMPLES_DIR) -> list[Path]:
    """Regenerate every shipped example (``flange_family.csv`` is the input and is kept)."""
    outdir.mkdir(parents=True, exist_ok=True)
    written = [sldmat_gen.write_sldmat(sldmat_gen.load_catalog(), outdir / EXAMPLE_MATERIALS)]
    table = design_table_gen.compile_file(outdir / EXAMPLE_FAMILY, part_name="Flange")
    written.append(design_table_gen.write_xlsx(table, outdir / EXAMPLE_DESIGN_TABLE))
    for spec in gauge_table_gen.SPECS.values():
        written.extend(gauge_table_gen.write_all(spec, outdir))
    return written


def _cmd_materials(args: argparse.Namespace) -> int:
    materials = sldmat_gen.load_catalog(args.catalog)
    if args.list:
        for m in materials:
            print(f"{m.classification:16s} {m.name:28s} E={m.E_GPa:g} GPa  nu={m.nu:g}  rho={m.rho_kg_m3:g}  "
                  f"Rm={m.tensile_MPa:g}  Re={m.yield_MPa:g} MPa   [{m.standard}]")
        return 0
    path = sldmat_gen.write_sldmat(materials, args.output)
    print(f"wrote {path} ({len(materials)} materials, validated)")
    return 0


def _cmd_validate(args: argparse.Namespace) -> int:
    report = sldmat_gen.validate_sldmat(Path(args.file))
    for warning in report.warnings:
        print(f"warning: {warning}")
    for error in report.errors:
        print(f"error: {error}")
    print(f"{args.file}: {report.materials_checked} material(s) checked, "
          f"{'OK' if report.ok else str(len(report.errors)) + ' error(s)'}")
    return 0 if report.ok else 1


def _cmd_design_table(args: argparse.Namespace) -> int:
    try:
        table = design_table_gen.compile_file(args.input, part_name=args.part)
    except design_table_gen.DesignTableError as exc:
        for error in exc.errors:
            print(f"error: {error}", file=sys.stderr)
        return 1
    for warning in table.warnings:
        print(f"warning: {warning}")
    path = design_table_gen.write_table(table, args.output)
    print(f"wrote {path} ({len(table.rows)} configurations, {len(table.header)} columns)")
    return 0


def _cmd_gauge_table(args: argparse.Namespace) -> int:
    try:
        specs = gauge_table_gen.resolve(args.material)
    except KeyError as exc:
        print(f"error: {exc.args[0]}", file=sys.stderr)
        return 1
    for spec in specs:
        for path in gauge_table_gen.write_all(spec, args.outdir):
            print(f"wrote {path}")
    return 0


def _cmd_examples(args: argparse.Namespace) -> int:
    for path in build_examples(Path(args.outdir)):
        print(f"wrote {path}")
    return 0


def make_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="sw_tables", description=__doc__)
    parser.add_argument("--version", action="version", version=f"sw_tables {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("materials", help="generate the .sldmat material library from the JSON catalog")
    p.add_argument("-o", "--output", default="engineering_materials.sldmat")
    p.add_argument("--catalog", help="alternative catalog JSON (default: data/engineering_materials.json)")
    p.add_argument("--list", action="store_true", help="print the catalog and exit")
    p.set_defaults(func=_cmd_materials)

    p = sub.add_parser("validate", help="validate a .sldmat file (XML structure + physics)")
    p.add_argument("file")
    p.set_defaults(func=_cmd_validate)

    p = sub.add_parser("design-table", help="compile a CSV/JSON/YAML family into a Design Table (.xlsx/.csv)")
    p.add_argument("input")
    p.add_argument("-o", "--output", required=True)
    p.add_argument("--part", help="part name for the title row (default: derived from the input)")
    p.set_defaults(func=_cmd_design_table)

    p = sub.add_parser("gauge-table", help="generate sheet-metal gauge table (.xlsx) and bend table (.txt)")
    p.add_argument("--material", default="all", help="steel | stainless304 | aluminum | all (default)")
    p.add_argument("--outdir", default=".")
    p.set_defaults(func=_cmd_gauge_table)

    p = sub.add_parser("examples", help="regenerate every file in examples/")
    p.add_argument("--outdir", default=str(EXAMPLES_DIR))
    p.set_defaults(func=_cmd_examples)
    return parser


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):  # never crash on paths the console cannot encode
            stream.reconfigure(errors="replace")
    args = make_parser().parse_args(argv)
    try:
        return args.func(args)
    except (sldmat_gen.CatalogError, design_table_gen.DesignTableError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
