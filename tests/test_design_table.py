import json
from pathlib import Path

import pytest
from openpyxl import load_workbook

from sw_tables import design_table_gen as dt

ROOT = Path(__file__).resolve().parent.parent
FAMILY = ROOT / "examples" / "flange_family.csv"


def _rows(**overrides):
    base = [
        {"configuration": "A", "part_number": "P-A", "D1@Sketch1": "10", "$STATE@Cut-Extrude1": "U"},
        {"configuration": "B", "part_number": "P-B", "D1@Sketch1": "12.5", "$STATE@Cut-Extrude1": "S"},
    ]
    for i, row in enumerate(base):
        row.update({k: v for k, v in overrides.items() if k != "_all"})
    return base


def _errors(rows):
    with pytest.raises(dt.DesignTableError) as info:
        dt.compile_table(rows, "Part")
    return info.value.errors


def test_xlsx_title_header_and_cells(tmp_path):
    table = dt.compile_file(FAMILY, part_name="Flange")
    out = dt.write_xlsx(table, tmp_path / "t.xlsx")
    sheet = load_workbook(out).active
    assert sheet["A1"].value == "Design Table for: Flange"
    header = [c.value for c in sheet[2]]
    assert header == [
        "$CONFIGURATION", "$PARTNUMBER", "$DESCRIPTION",
        "D1@Sketch1", "D2@Sketch1", "D3@Sketch1", "D1@Sketch2", "D1@Boss-Extrude1",
        "$STATE@Cut-Extrude1", "$PRP@Material", "$PRP@Revision", "$USER_NOTES",
    ]
    assert sheet.max_row == 2 + 6
    first = [c.value for c in sheet[3]]
    assert first[:4] == ["DN50", "FL-050", "Plate flange DN50 (illustrative)", 165]
    assert first[6:] == [18, 18, "S", "S235JR", "A", "Illustrative envelope; verify against EN 1092-1"]
    assert sheet["E3"].value == 125 and sheet["F3"].value == 61.5     # numeric, not text
    assert isinstance(sheet["D3"].value, int)


def test_state_values_are_normalised():
    table = dt.compile_file(FAMILY, part_name="Flange")
    column = table.header.index("$STATE@Cut-Extrude1")
    assert [r[column] for r in table.rows] == ["S", "S", "S", "U", "U", "U"]


def test_dimension_columns_keep_input_order_between_description_and_state():
    table = dt.compile_table(_rows(), "Part")
    assert table.header == ["$CONFIGURATION", "$PARTNUMBER", "D1@Sketch1", "$STATE@Cut-Extrude1"]


def test_solidworks_syntax_headers_pass_through():
    rows = [{"$CONFIGURATION": "A", "$PARTNUMBER": "1", "$description": "d", "$prp@Revision": "B", "$user_notes": "n"}]
    table = dt.compile_table(rows, "Part")
    assert table.header == ["$CONFIGURATION", "$PARTNUMBER", "$DESCRIPTION", "$PRP@Revision", "$USER_NOTES"]


def test_csv_output_roundtrip(tmp_path):
    table = dt.compile_file(FAMILY, part_name="Flange")
    out = dt.write_table(table, tmp_path / "t.csv")
    lines = out.read_text(encoding="utf-8-sig").splitlines()
    assert lines[0].startswith("Design Table for: Flange")
    assert lines[1].startswith("$CONFIGURATION,$PARTNUMBER,$DESCRIPTION,D1@Sketch1")
    assert len(lines) == 8


def test_json_input_with_part_name(tmp_path):
    src = tmp_path / "fam.json"
    src.write_text(json.dumps({"part_name": "Bracket", "configurations": _rows()}), encoding="utf-8")
    table = dt.compile_file(src)
    assert table.title == "Design Table for: Bracket"
    assert len(table.rows) == 2


def test_part_name_defaults_to_file_stem():
    assert dt.compile_file(FAMILY).part_name == "flange"


def test_unsupported_formats(tmp_path):
    with pytest.raises(dt.DesignTableError):
        dt.load_family(tmp_path / "x.txt")
    with pytest.raises(dt.DesignTableError):
        dt.write_table(dt.compile_table(_rows(), "P"), tmp_path / "x.ods")


# ----------------------------------------------------------------- negative --
@pytest.mark.parametrize("bad", ["X", "maybe", "", "1", "SUPPRESS"])
def test_invalid_state_value(bad):
    errors = _errors(_rows(**{"$STATE@Cut-Extrude1": bad}))
    assert any("$STATE@Cut-Extrude1" in e for e in errors)


@pytest.mark.parametrize("good,expected", [("s", "S"), ("u", "U"), ("Suppressed", "S"), ("unsuppressed", "U")])
def test_valid_state_spellings(good, expected):
    table = dt.compile_table(_rows(**{"$STATE@Cut-Extrude1": good}), "P")
    assert table.rows[0][table.header.index("$STATE@Cut-Extrude1")] == expected


def test_duplicate_configuration_names_case_insensitive():
    rows = _rows()
    rows[1]["configuration"] = "a"
    assert any("duplicate configuration" in e for e in _errors(rows))


@pytest.mark.parametrize("name", ["A@B", "A/B", "A\\B"])
def test_illegal_characters_in_configuration_name(name):
    rows = _rows()
    rows[0]["configuration"] = name
    assert any("illegal character" in e for e in _errors(rows))


def test_missing_partnumber_column():
    rows = [{k: v for k, v in r.items() if k != "part_number"} for r in _rows()]
    assert any("$PARTNUMBER" in e for e in _errors(rows))


def test_blank_partnumber_cell():
    rows = _rows()
    rows[1]["part_number"] = "  "
    assert any("empty $PARTNUMBER" in e for e in _errors(rows))


def test_missing_configuration_column_and_empty_name():
    rows = [{k: v for k, v in r.items() if k != "configuration"} for r in _rows()]
    assert any("configuration-name column" in e for e in _errors(rows))
    rows = _rows()
    rows[0]["configuration"] = ""
    assert any("empty configuration name" in e for e in _errors(rows))


def test_non_numeric_dimension():
    rows = _rows()
    rows[0]["D1@Sketch1"] = "ten"
    assert any("must be a number" in e for e in _errors(rows))
    rows[0]["D1@Sketch1"] = "nan"
    assert any("must be a number" in e for e in _errors(rows))


def test_unknown_and_duplicate_columns():
    rows = _rows()
    rows[0]["colour"] = "red"
    assert any("unknown column 'colour'" in e for e in _errors(rows))
    rows = _rows()
    for r in rows:
        r["$PARTNUMBER"] = r["part_number"]
    assert any("duplicate column" in e for e in _errors(rows))
    rows = _rows()
    rows[0]["$BOGUS"] = "1"
    assert any("unknown column" in e for e in _errors(rows))


def test_all_errors_reported_together():
    rows = _rows(**{"$STATE@Cut-Extrude1": "X"})
    rows[0]["configuration"] = "A@1"
    errors = _errors(rows)
    assert len(errors) >= 3


def test_duplicate_part_number_is_warning_only():
    rows = _rows()
    rows[1]["part_number"] = "P-A"
    table = dt.compile_table(rows, "P")
    assert table.warnings and "repeats" in table.warnings[0]


def test_no_rows_and_empty_part_name():
    with pytest.raises(dt.DesignTableError):
        dt.compile_table([], "P")
    assert any("part name" in e for e in _errors_with_name(_rows(), " "))


def _errors_with_name(rows, name):
    with pytest.raises(dt.DesignTableError) as info:
        dt.compile_table(rows, name)
    return info.value.errors
