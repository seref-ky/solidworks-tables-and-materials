import csv
import math

import pytest
from openpyxl import load_workbook

from sw_tables import gauge_table_gen as gt


def test_ninety_degree_formulas_match_the_textbook():
    for spec in gt.SPECS.values():
        for row in gt.build_rows(spec):
            ba = (math.pi / 2) * (row.radius_mm + row.k_factor * row.thickness_mm)
            bd = 2 * (row.radius_mm + row.thickness_mm) - ba
            assert row.allowance(90) == pytest.approx(ba)
            assert row.deduction(90) == pytest.approx(bd)


def test_known_value():
    # t = 2, R = 2, K = 0.33, 90 deg -> BA = pi/2 * 2.66
    assert gt.bend_allowance(90, 2, 0.33, 2) == pytest.approx(4.17836, abs=1e-4)
    assert gt.bend_deduction(90, 2, 0.33, 2) == pytest.approx(3.82164, abs=1e-4)


def test_allowance_scales_linearly_with_angle():
    base = gt.bend_allowance(90, 3, 0.4, 2)
    for angle in gt.ANGLES_DEG:
        assert gt.bend_allowance(angle, 3, 0.4, 2) == pytest.approx(base * angle / 90)


def test_deduction_rejects_flat_and_reversed_angles():
    for angle in (0, 180, -5):
        with pytest.raises(ValueError):
            gt.bend_deduction(angle, 1, 0.33, 1)


@pytest.mark.parametrize("key,lo,hi", [("steel", 0.8, 6.0), ("stainless304", 0.8, 5.0), ("aluminum", 1.0, 6.0)])
def test_thickness_ranges(key, lo, hi):
    ts = gt.SPECS[key].thicknesses_mm
    assert min(ts) == lo and max(ts) == hi
    assert list(ts) == sorted(set(ts))


def test_ratios_and_k_factors_are_realistic():
    for spec in gt.SPECS.values():
        for row in gt.build_rows(spec):
            assert 0.5 <= row.ratio <= 3.0
            assert 0.30 <= row.k_factor <= 0.50
            assert row.radius_mm == pytest.approx(row.ratio * row.thickness_mm)


def test_k_factor_increases_with_ratio():
    spec = gt.SPECS["steel"]
    assert spec.k_factor(1.0) < spec.k_factor(2.0) < spec.k_factor(4.0)


def test_steel_note_flags_en10130_scope():
    assert "3.0 mm" in gt.SPECS["steel"].standard_note


@pytest.mark.parametrize("key", list(gt.SPECS))
def test_xlsx_contents(tmp_path, key):
    spec = gt.SPECS[key]
    xlsx, _ = gt.write_all(spec, tmp_path)
    wb = load_workbook(xlsx)
    assert wb.sheetnames == ["Gauge Table", "Bend Allowance", "Notes"]
    gauge = wb["Gauge Table"]
    assert gauge["A1"].value.startswith("Sheet Metal Gauge Table: ")
    assert [c.value for c in gauge[2]] == ["Gauge", "Thickness (mm)", "Inside Bend Radius (mm)", "R/t", "K-Factor"]
    rows = gt.build_rows(spec)
    assert gauge.max_row == 2 + len(rows)
    for r, row in zip(range(3, 3 + len(rows)), rows):
        assert gauge.cell(r, 2).value == row.thickness_mm
        assert gauge.cell(r, 3).value == pytest.approx(row.radius_mm)
        assert gauge.cell(r, 5).value == row.k_factor
    bend = wb["Bend Allowance"]
    header = [c.value for c in bend[2]]
    assert header[4:10] == [f"BA {a} deg" for a in gt.ANGLES_DEG]
    assert header[10:] == [f"BD {a} deg" for a in gt.ANGLES_DEG]
    first = [c.value for c in bend[3]]
    for i, angle in enumerate(gt.ANGLES_DEG):
        assert first[4 + i] == pytest.approx(rows[0].allowance(angle), abs=1e-4)
        assert first[10 + i] == pytest.approx(rows[0].deduction(angle), abs=1e-4)


@pytest.mark.parametrize("key", list(gt.SPECS))
def test_txt_is_tab_delimited_ascii_and_consistent(tmp_path, key):
    spec = gt.SPECS[key]
    _, txt = gt.write_all(spec, tmp_path)
    raw = txt.read_bytes()
    raw.decode("ascii")
    assert b"\t" in raw and b"\r" not in raw
    rows = list(csv.DictReader(raw.decode().splitlines(), delimiter="\t"))
    assert len(rows) == len(spec.thicknesses_mm) * len(gt.ANGLES_DEG)
    assert {int(r["Angle_deg"]) for r in rows} == set(gt.ANGLES_DEG)
    for r in rows:
        t, rad, k, a = float(r["Thickness_mm"]), float(r["InsideRadius_mm"]), float(r["KFactor"]), float(r["Angle_deg"])
        assert float(r["BendAllowance_mm"]) == pytest.approx(math.radians(a) * (rad + k * t), abs=1e-4)
        assert float(r["BendDeduction_mm"]) == pytest.approx(
            2 * (rad + t) * math.tan(math.radians(a) / 2) - math.radians(a) * (rad + k * t), abs=1e-4)


def test_resolve():
    assert [s.key for s in gt.resolve("all")] == ["steel", "stainless304", "aluminum"]
    assert gt.resolve("steel")[0].key == "steel"
    with pytest.raises(KeyError):
        gt.resolve("titanium")
