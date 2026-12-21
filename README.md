# SolidWorks Tables & Custom Material Library Generator

Python command-line tools that generate three kinds of configuration files for SolidWorks:

| Tool | Output | What it is for |
|---|---|---|
| `materials` | `*.sldmat` | Custom material library (12 EU/ISO engineering materials, SI units) |
| `design-table` | `*.xlsx` / `*.csv` | Design Table compiled from a plain parameter-family file, with validation |
| `gauge-table` | `*.xlsx` + `*.txt` | Sheet-metal gauge table and bend allowance / deduction table |

> **License and scope.** This is an MIT open-source toolkit. It generates standards-compliant XML (`.sldmat`) and Excel (`.xlsx`) configuration files meant for a user's own licensed SolidWorks desktop installation. There are no proprietary SolidWorks binaries or CAD files shipped. The MIT license covers this code and the generated data files only; use a SolidWorks license appropriate for your intended use, including commercial work.

> **What has and has not been verified.** The files were validated structurally and mathematically offline (XML well-formedness, schema layout, unit ranges, `G = E / (2(1+ν))`, header syntax, bend formulas, cell values). They were **not** imported into a live SolidWorks session, and the test suite does not do that either. Open each file once in your own SolidWorks and check it before relying on it.

## Install

Python 3.10 or newer.

```bash
pip install -r requirements.txt     # openpyxl (+ pytest for the tests)
```

No installation of the package itself is needed; run it from the repository root.

## Quickstart

```bash
python -m sw_tables materials -o my_materials.sldmat          # 12 materials from data/engineering_materials.json
python -m sw_tables materials --list                          # print the catalog
python -m sw_tables validate examples/engineering_materials_eu_iso.sldmat

python -m sw_tables design-table examples/flange_family.csv -o flange.xlsx --part Flange
python -m sw_tables gauge-table --material steel --outdir out # steel | stainless304 | aluminum | all
python -m sw_tables examples                                  # regenerate everything in examples/
```

Ready-made results are in [`examples/`](examples):

| File | Description |
|---|---|
| `engineering_materials_eu_iso.sldmat` | the 12-material library |
| `flange_family.csv` → `flange_design_table.xlsx` | design table input and output |
| `steel_sheetmetal_gauge_table.xlsx`, `steel_kfactor_bend_table.txt` | steel gauge and bend tables |
| `stainless304_*`, `aluminum_*` | the same for stainless 304 and aluminium |

## 1. Custom material library (`*.sldmat`)

`sw_tables/sldmat_gen.py` converts the catalog to the `<mstns:materials version="2008.03">` layout (`classification` → `material` → `physicalproperties`). All values are SI: `EX`, `GXY`, `SIGXT`, `SIGYLD` in Pa, `DENS` in kg/m³, `KX` in W/(m·K), `C` in J/(kg·K), `ALPX` in 1/K, `NUXY` dimensionless.

| Group | Materials |
|---|---|
| Steel | S235JR (1.0038), S355JR (1.0045), C45 (1.0503), 42CrMo4 (1.7225), AISI 304 (1.4301), AISI 316L (1.4404) |
| Aluminum Alloys | EN AW-6061-T6, EN AW-7075-T6, EN AW-5083-H111 |
| Plastics | ABS (Generic Molded), POM-C (Acetal Copolymer), PA66-GF30 (Dry-as-Molded) |

### Where the numbers come from (read this)

* **Metals, strength (`SIGXT`, `SIGYLD`)**: *standard minimum values* for the stated product form, condition and size (EN 10025-2, EN 10083-2/-3, EN 10088-2, EN 755-2, EN 485-2). These are guaranteed minimums, so they are conservative, not typical. Quenched-and-tempered steels (C45, 42CrMo4) lose strength as the section grows; the catalog states the size range it uses.
* **Metals, elastic and thermal values and density**: handbook nominals (typically ±a few percent).
* **Polymers**: *typical nominal* values from the range of commercial grades, **not** guaranteed minimums. ABS and POM-C: yield stress is stored as both `SIGXT` and `SIGYLD`. PA66-GF30 has no distinct yield, so `SIGYLD` is set equal to tensile strength. PA66-GF30 is anisotropic and moisture-sensitive; the entry is a dry, flow-direction, isotropic approximation. Use your resin supplier's datasheet for real simulation work.
* **`GXY` is derived**, never typed in: `GXY = EX / (2 (1 + NUXY))`, so every material is isotropic-consistent.
* Each material's `description` and `propertysource` attributes carry the standard, condition and value basis, so the provenance travels with the file. Edit `data/engineering_materials.json` to add or correct materials; the loader rejects implausible values.

### Validator

```python
from sw_tables.sldmat_gen import validate_sldmat
report = validate_sldmat("my_materials.sldmat")   # path, text or bytes
report.ok, report.errors, report.warnings
```

It checks well-formed XML, the root element and `version`, the classification/material/property structure, duplicate names, all nine properties present and numeric, `EX > 0`, `0 < NUXY < 0.5`, `DENS > 500`, `0 < SIGYLD ≤ SIGXT`, positive `KX`/`C`, plausible `ALPX`, and `GXY ≈ EX / (2(1+NUXY))` within 1 %.

### Installing in SolidWorks

1. Copy the `.sldmat` file to a folder you control (for example a shared engineering folder).
2. In SolidWorks: **Tools → Options → System Options → File Locations**.
3. In *Show folders for*, choose **Material Databases**, click **Add…** and select that folder.
4. Restart SolidWorks, then open the Material editor. The libraries appear under the new file name with the groups *Steel*, *Aluminum Alloys* and *Plastics*.

SolidWorks can also load a single `.sldmat` through *Edit Material → Open*. Make a backup of any library you already use before experimenting.

## 2. Design Table generator

Input: a CSV, JSON or YAML file with one row per configuration ([`examples/flange_family.csv`](examples/flange_family.csv)).

```csv
configuration,part_number,description,D1@Sketch1,D2@Sketch1,...,$STATE@Cut-Extrude1,material,revision,notes
DN50,FL-050,Plate flange DN50 (illustrative),165,125,...,S,S235JR,A,
```

Output layout (`Design Table for: Flange` in row 1, SolidWorks keywords in row 2, one configuration per row from row 3):

```
$CONFIGURATION  $PARTNUMBER  $DESCRIPTION  D1@Sketch1 ...  $STATE@Cut-Extrude1  $PRP@Material  $PRP@Revision  $USER_NOTES
```

Friendly headers (`configuration`, `part_number`, `description`, `material`, `revision`, `notes`) are mapped to the keywords; SolidWorks syntax (`$PARTNUMBER`, `$PRP@Weight`, `$STATE@Feature`) is also accepted. Every other column must be a `Name@Feature` dimension with a numeric value. Dimension values are in the document's units (mm in the example).

**Validation** (all problems are reported together; nothing is written when any exist):

* duplicate configuration names (case-insensitive) and empty names
* illegal characters `@`, `/`, `\` in configuration names
* missing `$PARTNUMBER` column or blank part-number cell (repeated part numbers give a warning)
* `$STATE@…` values other than `S`/`U` or `SUPPRESSED`/`UNSUPPRESSED` (normalised to `S`/`U`)
* non-numeric dimensions, unknown columns, duplicate columns

**The dimension and feature names in the example (`D1@Sketch1`, `Cut-Extrude1`, …) are placeholders.** Replace them with the names in your own part (select a dimension, or open *Insert → Tables → Design Table* once and read the names SolidWorks offers). The flange sizes in the example are illustrative envelope values; they are not a substitute for EN 1092-1.

Cell A2 carries the label `$CONFIGURATION`. As far as I know SolidWorks identifies configuration names by position (column A, from row 3) and does not interpret A2; if your SolidWorks version complains, clear A2.

### Using it in SolidWorks

1. Open the part and choose **Insert → Tables → Design Table**.
2. Select **From file**, browse to the generated `.xlsx`, optionally tick **Link to file**, and press OK.
3. SolidWorks creates one configuration per row. Check the configuration list and the feature states.

## 3. Sheet-metal gauge and bend tables

`gauge-table` writes, per material, a workbook (`Gauge Table`, `Bend Allowance`, `Notes` sheets) and a tab-delimited ASCII `.txt` bend table.

| Material | Thickness series (mm) | Inside radius R | K-factor |
|---|---|---|---|
| Steel DC01 (DIN EN 10130) | 0.8, 1.0, 1.25, 1.5, 2.0, 2.5, 3.0, 4.0, 5.0, 6.0 | 1.0 t (up to 3 mm), 1.5 t above | 0.33 |
| Stainless AISI 304 | 0.8, 1.0, 1.2, 1.5, 2.0, 2.5, 3.0, 4.0, 5.0 | 1.5 t (up to 3 mm), 2.0 t above | 0.38 / 0.43 |
| Aluminium EN AW-5052 / 6061 | 1.0, 1.5, 2.0, 2.5, 3.0, 4.0, 5.0, 6.0 | 1.5 t up to 2 mm, 2.0 t up to 4 mm, 3.0 t above | 0.33 / 0.40 |

Bend angles (deflection, 0° = flat): 30°, 45°, 60°, 90°, 120°, 135°.

```
BA = θ · (R + K·t)                      (θ in radians)   ->  90°: (π/2)·(R + K·t)
BD = 2·(R + t)·tan(θ/2) − BA                              ->  90°: 2·(R + t) − BA
```

Honest limits of the data:

* DIN EN 10130 covers cold-rolled flat steel up to 3.0 mm. The 4.0–6.0 mm steel gauges are common hot-rolled sheet stock and are outside that standard; the workbook notes say so.
* R/t and K-factors are **shop rule-of-thumb starting values** (K ≈ 0.33 / 0.40 / 0.50 for R/t below 2 / 2–4 / above 4; harder stainless starts higher), not measured process data. The real K-factor depends on tooling, die opening, grain direction and material lot. Calibrate with test bends.
* The aluminium radii are chosen for 5052-H32. EN AW-6061-T6 usually needs R ≥ 3–4 t or a softer temper to avoid cracking.

### Using it in SolidWorks

* **Gauge table**: in the Sheet Metal (Base-Flange) PropertyManager enable **Use gauge table**, browse to the `.xlsx`, then choose the gauge row. The workbook keeps a plain layout (gauge, thickness, radius, R/t, K-factor); if your SolidWorks version expects a different column order, arrange the columns of the `Gauge Table` sheet accordingly.
* **Bend allowance table**: the `Bend Allowance` sheet shows BA/BD per thickness and angle. The `.txt` is a long-format table (one row per thickness and angle) for review and scripting; to use the numbers in SolidWorks, copy them into a bend-table layout in Excel (or the SolidWorks bend-table editor). Direct import of this `.txt` into SolidWorks has not been tested.

## Tests

```bash
pytest -v
```

The suite checks: XML parsing and `G = E/(2(1+ν))` on all 12 materials; the validator's negative cases (ν ≥ 0.5, low density, bad shear modulus, malformed XML, duplicates); Design Table header and cell contents plus negative tests (invalid `$STATE`, duplicate or illegal configuration names, missing `$PARTNUMBER`); the bend formulas against textbook values and the `.xlsx`/`.txt` outputs; that the shipped examples match the generators; and that the repository contains no personal paths or secrets. None of it launches SolidWorks.

## Layout

```
sw_tables/            sldmat_gen.py  design_table_gen.py  gauge_table_gen.py  cli.py
data/                 engineering_materials.json   (catalog with standards and value basis)
examples/             generated, ready-to-open files
tests/
```

## Disclaimer

Material and bend data are provided for early-stage design and simulation set-up. Confirm values against the current edition of the relevant standard, your supplier's certificates and your own bend trials before releasing parts for manufacture. The software is provided "as is" under the MIT License.

## License

MIT, Copyright (c) 2026 Şeref Kaya. See [LICENSE](LICENSE).
