"""The repository must be free of personal paths and secrets."""
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# Built from fragments so this file does not contain the strings it hunts for.
FORBIDDEN = [
    "C:" + "\\Users", "C:" + "/Users", "D:" + "\\", "D:" + "/", "Obs" + "idian", "." + "secrets",
    "Seref" + "OS", "tugce" + "sref", "seref" + "@", "/Us" + "ers/",
]
SKIP_DIRS = {"__pycache__", ".pytest_cache", ".git", ".venv"}


def _files():
    for path in ROOT.rglob("*"):
        if path.is_file() and not (set(path.relative_to(ROOT).parts) & SKIP_DIRS):
            yield path


def _text_of(path: Path) -> str:
    if path.suffix == ".xlsx":
        with zipfile.ZipFile(path) as archive:
            return "\n".join(archive.read(n).decode("utf-8", "replace") for n in archive.namelist())
    return path.read_bytes().decode("utf-8", "replace")


def test_no_forbidden_strings_anywhere():
    hits = []
    for path in _files():
        if path.name == Path(__file__).name:
            continue
        text = _text_of(path)
        hits += [f"{path.relative_to(ROOT)}: {needle}" for needle in FORBIDDEN if needle in text]
    assert not hits, hits


def test_no_compiled_or_proprietary_binaries():
    bad = [p for p in _files() if p.suffix.lower() in {".sldprt", ".sldasm", ".slddrw", ".pyc", ".exe", ".dll"}]
    assert not bad


def test_license_and_readme_statements():
    assert "MIT License" in (ROOT / "LICENSE").read_text(encoding="utf-8")
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "licensed SolidWorks desktop installation" in readme
    assert "no proprietary SolidWorks binaries or CAD files" in readme.replace("\n", " ")
