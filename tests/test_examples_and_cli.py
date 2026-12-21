import filecmp
from pathlib import Path

import pytest
from openpyxl import load_workbook

from sw_tables import cli
from sw_tables import sldmat_gen as sg

ROOT = Path(__file__).resolve().parent.parent
EXAMPLES = ROOT / "examples"
REQUIRED = [
    "engineering_materials_eu_iso.sldmat", "flange_family.csv", "flange_design_table.xlsx",
    "steel_sheetmetal_gauge_table.xlsx", "steel_kfactor_bend_table.txt",
]


@pytest.mark.parametrize("name", REQUIRED)
def test_required_examples_exist(name):
    assert (EXAMPLES / name).is_file() and (EXAMPLES / name).stat().st_size > 0


def test_shipped_examples_match_current_generators(tmp_path):
    (tmp_path / "flange_family.csv").write_bytes((EXAMPLES / "flange_family.csv").read_bytes())
    cli.build_examples(tmp_path)
    for name in ("engineering_materials_eu_iso.sldmat", "steel_kfactor_bend_table.txt",
                 "stainless304_kfactor_bend_table.txt", "aluminum_kfactor_bend_table.txt"):
        assert filecmp.cmp(EXAMPLES / name, tmp_path / name, shallow=False), f"{name} is stale; run: python -m sw_tables examples"
    for name in ("flange_design_table.xlsx", "steel_sheetmetal_gauge_table.xlsx",
                 "stainless304_sheetmetal_gauge_table.xlsx", "aluminum_sheetmetal_gauge_table.xlsx"):
        a, b = load_workbook(EXAMPLES / name), load_workbook(tmp_path / name)
        assert a.sheetnames == b.sheetnames
        for sheet in a.sheetnames:
            assert [[c.value for c in r] for r in a[sheet].iter_rows()] == [[c.value for c in r] for r in b[sheet].iter_rows()], name


def test_shipped_sldmat_validates():
    assert sg.validate_sldmat(EXAMPLES / "engineering_materials_eu_iso.sldmat").ok


def test_cli_materials_validate_and_list(tmp_path, capsys):
    out = tmp_path / "lib.sldmat"
    assert cli.main(["materials", "-o", str(out)]) == 0
    assert cli.main(["validate", str(out)]) == 0
    assert "12 material(s) checked, OK" in capsys.readouterr().out
    assert cli.main(["materials", "--list"]) == 0
    assert "S235JR" in capsys.readouterr().out


def test_cli_validate_fails_on_bad_file(tmp_path, capsys):
    bad = tmp_path / "bad.sldmat"
    bad.write_text("<nope>", encoding="utf-8")
    assert cli.main(["validate", str(bad)]) == 1


def test_cli_design_table_ok_and_error(tmp_path, capsys):
    out = tmp_path / "t.xlsx"
    assert cli.main(["design-table", str(EXAMPLES / "flange_family.csv"), "-o", str(out), "--part", "Flange"]) == 0
    assert out.is_file()
    bad = tmp_path / "bad.csv"
    bad.write_text("configuration,part_number,D1@Sketch1\nA@1,P1,5\n", encoding="utf-8")
    assert cli.main(["design-table", str(bad), "-o", str(tmp_path / "x.xlsx")]) == 1
    assert "illegal character" in capsys.readouterr().err


def test_cli_gauge_table(tmp_path, capsys):
    assert cli.main(["gauge-table", "--material", "steel", "--outdir", str(tmp_path)]) == 0
    assert (tmp_path / "steel_sheetmetal_gauge_table.xlsx").is_file()
    assert cli.main(["gauge-table", "--material", "unobtainium", "--outdir", str(tmp_path)]) == 1
