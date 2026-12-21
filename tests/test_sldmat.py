import json
import xml.etree.ElementTree as ET

import pytest

from sw_tables import sldmat_gen as sg

EXPECTED = [
    "S235JR (1.0038)", "S355JR (1.0045)", "C45 (1.0503)", "42CrMo4 (1.7225)",
    "AISI 304 (1.4301)", "AISI 316L (1.4404)",
    "EN AW-6061-T6", "EN AW-7075-T6", "EN AW-5083-H111",
    "ABS (Generic Molded)", "POM-C (Acetal Copolymer)", "PA66-GF30 (Dry-as-Molded)",
]


@pytest.fixture(scope="module")
def materials():
    return sg.load_catalog()


@pytest.fixture(scope="module")
def parsed(materials, tmp_path_factory):
    path = sg.write_sldmat(materials, tmp_path_factory.mktemp("sldmat") / "lib.sldmat")
    return path, ET.parse(path).getroot()


def test_catalog_has_the_twelve_requested_materials(materials):
    assert [m.name for m in materials] == EXPECTED


def test_catalog_documents_value_basis_honestly(materials):
    for m in materials:
        assert m.standard and m.source and m.condition
        assert "minimum" in m.strength_basis or "typical nominal" in m.strength_basis
        assert "nominal" in m.physical_basis
    polymers = [m for m in materials if m.classification == "Plastics"]
    assert len(polymers) == 3
    assert all("not a guaranteed minimum" in m.strength_basis.lower() for m in polymers)


def test_file_is_utf8_with_expected_root(parsed):
    path, root = parsed
    raw = path.read_bytes()
    assert raw.startswith(b'<?xml version="1.0" encoding="UTF-8"?>')
    raw.decode("utf-8")
    assert root.tag == f"{{{sg.SLDMAT_NS}}}materials"
    assert root.get("version") == "2008.03"


def test_structure_and_names(parsed):
    _, root = parsed
    classes = {c.get("name"): c for c in root.findall("classification")}
    assert set(classes) == {"Steel", "Aluminum Alloys", "Plastics"}
    names = [m.get("name") for c in root for m in c]
    assert names == EXPECTED
    for c in root:
        for m in c:
            assert m.get("description") and m.get("propertysource")
            tags = [p.tag for p in m.find("physicalproperties")]
            assert tags == ["EX", "NUXY", "GXY", "DENS", "SIGXT", "SIGYLD", "KX", "C", "ALPX"]


def test_shear_modulus_matches_isotropic_relation_for_all_12(parsed):
    _, root = parsed
    count = 0
    for m in root.iter("material"):
        p = {n.tag: float(n.get("value")) for n in m.find("physicalproperties")}
        assert p["GXY"] == pytest.approx(p["EX"] / (2 * (1 + p["NUXY"])), rel=1e-6), m.get("name")
        assert p["EX"] > 0 and 0 < p["NUXY"] < 0.5 and p["DENS"] > 500
        assert 0 < p["SIGYLD"] <= p["SIGXT"]
        count += 1
    assert count == 12


@pytest.mark.parametrize("name,ex_gpa,rho", [
    ("EN AW-6061-T6", 70, 2700), ("AISI 304 (1.4301)", 200, 7900), ("S355JR (1.0045)", 210, 7850),
])
def test_si_unit_conversion_spot_checks(materials, name, ex_gpa, rho):
    m = next(x for x in materials if x.name == name)
    props = m.si_properties()
    assert props["EX"] == pytest.approx(ex_gpa * 1e9)
    assert props["DENS"] == rho


def test_metal_strength_ordering_is_plausible(materials):
    by = {m.name: m for m in materials}
    assert by["S355JR (1.0045)"].yield_MPa > by["S235JR (1.0038)"].yield_MPa
    assert by["42CrMo4 (1.7225)"].yield_MPa > by["C45 (1.0503)"].yield_MPa
    assert by["EN AW-7075-T6"].yield_MPa > by["EN AW-6061-T6"].yield_MPa > by["EN AW-5083-H111"].yield_MPa


def test_generated_file_validates(parsed):
    report = sg.validate_sldmat(parsed[0])
    assert report.ok, report.errors
    assert report.materials_checked == 12


def test_validate_accepts_text_and_bytes(parsed):
    text = parsed[0].read_text(encoding="utf-8")
    assert sg.validate_sldmat(text).ok
    assert sg.validate_sldmat(text.encode("utf-8")).ok


# ---------------------------------------------------------------- negative --
def _mutate(materials, **changes):
    first = materials[0]
    from dataclasses import replace
    return [replace(first, **changes)] + list(materials[1:])


def _doc(materials):
    return sg.build_sldmat(materials)


@pytest.mark.parametrize("bad_nu", [0.5, 0.51, 0.0, -0.1])
def test_validator_rejects_poisson_out_of_range(materials, bad_nu):
    report = sg.validate_sldmat(_doc(_mutate(materials, nu=bad_nu)))
    assert not report.ok
    assert any("NUXY" in e for e in report.errors)


def test_validator_rejects_low_density(materials):
    report = sg.validate_sldmat(_doc(_mutate(materials, rho_kg_m3=450)))
    assert any("DENS" in e for e in report.errors)


def test_validator_rejects_non_positive_modulus(materials):
    report = sg.validate_sldmat(_doc(_mutate(materials, E_GPa=0)))
    assert any("EX" in e for e in report.errors)


def test_validator_rejects_yield_above_tensile(materials):
    report = sg.validate_sldmat(_doc(_mutate(materials, yield_MPa=999)))
    assert any("SIGYLD" in e for e in report.errors)


def test_validator_detects_inconsistent_shear_modulus(materials):
    doc = _doc(materials).replace('value="8.07692308e+10"', 'value="9.5e+10"', 1)
    report = sg.validate_sldmat(doc)
    assert any("GXY" in e and "inconsistent" in e for e in report.errors)


def test_validator_rejects_malformed_xml():
    assert not sg.validate_sldmat("<mstns:materials><oops></mstns:materials>").ok


def test_validator_rejects_wrong_root_and_version(materials):
    doc = _doc(materials)
    assert not sg.validate_sldmat(doc.replace('version="2008.03"', 'version="1999.01"')).ok
    assert not sg.validate_sldmat(doc.replace(sg.SLDMAT_NS, "http://example.invalid/ns")).ok


def test_validator_rejects_missing_property_and_duplicates(materials):
    doc = _doc(materials)
    no_dens = "\n".join(l for i, l in enumerate(doc.splitlines()) if not (i == 8 and "<DENS" in l))
    assert any("DENS" in e for e in sg.validate_sldmat(no_dens).errors)
    dup = _doc([materials[0], materials[0]])
    assert any("duplicate" in e for e in sg.validate_sldmat(dup).errors)


def test_validator_rejects_non_numeric_value(materials):
    doc = _doc(materials).replace('value="7850"', 'value="heavy"', 1)
    assert any("non-numeric" in e for e in sg.validate_sldmat(doc).errors)


def test_catalog_loader_rejects_bad_poisson(tmp_path):
    data = json.loads(sg.DEFAULT_CATALOG.read_text(encoding="utf-8"))
    data["materials"][0]["nu"] = 0.5
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(sg.CatalogError, match="NUXY"):
        sg.load_catalog(bad)


def test_catalog_loader_rejects_missing_keys_and_garbage(tmp_path):
    data = json.loads(sg.DEFAULT_CATALOG.read_text(encoding="utf-8"))
    del data["materials"][0]["rho_kg_m3"]
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(sg.CatalogError, match="missing keys"):
        sg.load_catalog(bad)
    junk = tmp_path / "junk.json"
    junk.write_text("{not json", encoding="utf-8")
    with pytest.raises(sg.CatalogError):
        sg.load_catalog(junk)


def test_special_characters_are_escaped(materials):
    from dataclasses import replace
    tricky = replace(materials[0], name='Test "A" & <B>', description="x < y & z")
    doc = sg.build_sldmat([tricky])
    ET.fromstring(doc.encode("utf-8"))
    assert sg.validate_sldmat(doc).ok
