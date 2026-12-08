"""Open a college workbook for reading values, even when its charts are damaged.

Some workbooks (the mentor's batch file is one) carry chart XML that openpyxl refuses. Charts and
drawings hold no marks, so a temporary copy without them is read instead. The original file is
never changed.
"""

import re
import tempfile
import zipfile
from pathlib import Path

import openpyxl
from openpyxl.workbook import Workbook


def _strip(src: Path, dst: Path) -> None:
    with zipfile.ZipFile(src) as zin, zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            name = item.filename
            if name.startswith(("xl/charts/", "xl/drawings/")):
                continue
            data = zin.read(name)
            if name == "[Content_Types].xml":
                data = re.sub(rb"<Override[^>]*/(charts|drawings)/[^>]*/>", b"", data)
            elif name.startswith("xl/worksheets/_rels/") and name.endswith(".rels"):
                data = re.sub(rb"<Relationship [^>]*drawings/[^>]*/>", b"", data)
            elif name.startswith("xl/worksheets/sheet") and name.endswith(".xml"):
                data = re.sub(rb"<drawing [^>]*/>", b"", data)
                data = re.sub(rb"<legacyDrawing [^>]*/>", b"", data)
            zout.writestr(item, data)


def load_values(path: str | Path) -> Workbook:
    """The workbook with cached values (formulas are never evaluated)."""
    path = Path(path)
    try:
        return openpyxl.load_workbook(path, data_only=True)
    except Exception:  # noqa: BLE001 - damaged chart parts raise assorted errors
        with tempfile.TemporaryDirectory() as folder:
            copy = Path(folder) / "values.xlsx"
            _strip(path, copy)
            return openpyxl.load_workbook(copy, data_only=True)
