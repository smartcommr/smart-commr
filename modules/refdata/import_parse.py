"""
Uploaded geo-import file → the plain row dicts `GeoImportService` validates (W-SYS-011).

The parser itself moved to `common/xlsx_import.py` in phase 52, when communities and
the plan grids gained the same template-and-upload import; this module keeps the name
its callers and tests import.
"""

from common.xlsx_import import _cell, parse_upload  # noqa: F401 — re-exported

__all__ = ["parse_upload"]
