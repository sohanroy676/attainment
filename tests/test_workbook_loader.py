"""The workbook loader reads values even when a chart part is broken."""

import sys
import zipfile
from pathlib import Path

import openpyxl
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
from workbook_loader import load_values  # noqa: E402

pytestmark = pytest.mark.unit


def _broken_chart_copy(tmp_path: Path) -> Path:
    plain = tmp_path / "plain.xlsx"
    wb = openpyxl.Workbook()
    wb.active["A1"] = 42
    wb.save(plain)
    broken = tmp_path / "broken.xlsx"
    with zipfile.ZipFile(plain) as zin, zipfile.ZipFile(broken, "w") as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename == "xl/worksheets/sheet1.xml":
                data = data.replace(
                    b"</worksheet>", b'<drawing r:id="rId1" xmlns:r="x"/></worksheet>'
                )
            if item.filename == "[Content_Types].xml":
                data = data.replace(
                    b"</Types>",
                    b'<Override PartName="/xl/charts/chart1.xml" ContentType="x"/></Types>',
                )
            zout.writestr(item, data)
        zout.writestr("xl/charts/chart1.xml", "<not-valid")
        zout.writestr(
            "xl/worksheets/_rels/sheet1.xml.rels",
            "<Relationships>"
            '<Relationship Id="rId1" Target="../drawings/drawing1.xml"/>'
            "</Relationships>",
        )
    return broken


def test_a_workbook_with_a_broken_chart_still_gives_its_values(tmp_path: Path) -> None:
    wb = load_values(_broken_chart_copy(tmp_path))
    assert wb.active["A1"].value == 42


def test_a_plain_workbook_is_read_directly(tmp_path: Path) -> None:
    plain = tmp_path / "p.xlsx"
    wb = openpyxl.Workbook()
    wb.active["B2"] = "x"
    wb.save(plain)
    assert load_values(plain).active["B2"].value == "x"
