"""Geo import: dry-run reports errors without writing; commit path writes (W-SYS-011).

Covers both file formats the endpoint accepts — the template's `.xlsx` and plain CSV.
"""

import io

import pytest

from audit.services import AuditService
from identity.enums import Permission
from identity.tests.factories import UserFactory, user_with_permissions
from refdata.import_parse import parse_upload
from refdata.models import Ward
from refdata.services import GeoImportService

from .factories import LGAFactory

pytestmark = pytest.mark.django_db


def _admin():
    return user_with_permissions(Permission.MANAGE_REFERENCE_DATA)


class _Upload:
    """The slice of Django's UploadedFile that `parse_upload` touches."""

    def __init__(self, name: str, raw: bytes, content_type: str = ""):
        self.name = name
        self.content_type = content_type
        self._raw = raw

    def read(self) -> bytes:
        return self._raw


def _xlsx(rows: list[list], header: list[str] | None = None) -> bytes:
    from openpyxl import Workbook

    wb = Workbook()
    wb.active.append(header or ["lga_code", "code", "name_en", "name_ha", "sort_order"])
    for row in rows:
        wb.active.append(row)
    bio = io.BytesIO()
    wb.save(bio)
    return bio.getvalue()


def test_dry_run_reports_errors_and_writes_nothing():
    admin = _admin()
    LGAFactory(code="LGX")
    rows = [
        {"lga_code": "LGX", "code": "w1", "name_en": "Ward One"},
        {"lga_code": "NOPE", "code": "w2", "name_en": "Bad Parent"},
        {"lga_code": "LGX", "code": "w3", "name_en": ""},  # missing name
    ]
    res = GeoImportService.import_rows(admin, "ward", rows, commit=False)
    report = res["data"]
    assert report["committed"] is False
    assert report["valid"] == 1
    assert report["error_count"] == 2
    assert Ward.objects.count() == 0


def test_commit_with_errors_writes_nothing():
    admin = _admin()
    LGAFactory(code="LGY")
    rows = [{"lga_code": "NOPE", "code": "w", "name_en": "X"}]
    res = GeoImportService.import_rows(admin, "ward", rows, commit=True)
    assert res["data"]["committed"] is False
    assert Ward.objects.count() == 0


def test_commit_valid_rows_writes():
    admin = _admin()
    lga = LGAFactory(code="LGZ")
    rows = [
        {"lga_code": "LGZ", "code": "w1", "name_en": "Ward 1"},
        {"lga_code": "LGZ", "code": "w2", "name_en": "Ward 2"},
    ]
    res = GeoImportService.import_rows(admin, "ward", rows, commit=True)
    assert res["data"]["committed"] is True
    assert Ward.objects.filter(lga=lga).count() == 2


def test_import_requires_permission():
    res = GeoImportService.import_rows(UserFactory(), "ward", [], commit=False)
    assert res["error_code"] == "FORBIDDEN"


def test_blank_code_cell_is_derived_from_the_name():
    """The template lets `code` be left blank — one is minted (W-SYS-012)."""
    admin = _admin()
    LGAFactory(code="LG-D")
    rows = [{"lga_code": "LG-D", "code": "", "name_en": "Derived Ward"}, {"lga_code": "LG-D", "name_en": "Derived Ward"}]
    res = GeoImportService.import_rows(admin, "ward", rows, commit=True)
    assert res["data"]["committed"] is True
    # Second row collides with the first's derived code inside the same batch.
    assert set(Ward.objects.values_list("code", flat=True)) == {"LG-D-DERIVED-WARD", "LG-D-DERIVED-WARD-2"}


def test_derived_code_avoids_one_already_in_the_database():
    admin = _admin()
    lga = LGAFactory(code="LG-E")
    Ward.objects.create(lga=lga, code="LG-E-EXISTING", name_en="Existing")
    res = GeoImportService.import_rows(admin, "ward", [{"lga_code": "LG-E", "name_en": "Existing"}], commit=True)
    assert res["data"]["committed"] is True
    assert Ward.objects.filter(lga=lga, code="LG-E-EXISTING-2").exists()


def test_an_explicitly_duplicated_code_is_still_a_row_error():
    """A code the admin typed is theirs — never silently renamed to -2."""
    admin = _admin()
    lga = LGAFactory(code="LG-F")
    Ward.objects.create(lga=lga, code="dup", name_en="First")
    res = GeoImportService.import_rows(admin, "ward", [{"lga_code": "LG-F", "code": "dup", "name_en": "Second"}], commit=False)
    assert res["data"]["error_count"] == 1
    assert "Duplicate code 'dup'" in res["data"]["errors"][0]["error"]


def test_non_numeric_sort_order_is_a_row_error_not_a_crash():
    admin = _admin()
    LGAFactory(code="LG-G")
    rows = [{"lga_code": "LG-G", "code": "w1", "name_en": "Fine", "sort_order": "2"}, {"lga_code": "LG-G", "code": "w2", "name_en": "Bad", "sort_order": "first"}]
    res = GeoImportService.import_rows(admin, "ward", rows, commit=False)
    assert res["data"]["valid"] == 1
    assert res["data"]["error_count"] == 1
    assert "sort_order" in res["data"]["errors"][0]["error"]


def test_commit_audits_the_file_provenance():
    """FR-W-011: the import is audited with the file's hash."""
    admin = _admin()
    LGAFactory(code="LG-H")
    source = {"filename": "wards.xlsx", "file_sha256": "abc123"}
    GeoImportService.import_rows(admin, "ward", [{"lga_code": "LG-H", "name_en": "W"}], commit=True, source=source)
    metadata = AuditService.search(filters={"entity_type": "refdata.Ward"})["data"]["results"][0]["metadata"]
    assert metadata["file_sha256"] == "abc123"
    assert metadata["filename"] == "wards.xlsx"
    assert metadata["created"] == 1


# --------------------------------------------------------------------------- #
# Upload parsing (`.xlsx` from the template, or CSV)
# --------------------------------------------------------------------------- #
def test_xlsx_upload_parses_and_commits():
    admin = _admin()
    lga = LGAFactory(code="LG-X")
    raw = _xlsx([["LG-X", "", "Ward One", "", 3], ["LG-X", "wx2", "Ward Two", "Yankin", None]])
    rows, source = parse_upload(_Upload("wards.xlsx", raw))
    res = GeoImportService.import_rows(admin, "ward", rows, commit=True, source=source)
    assert res["data"]["created"] == 2
    assert Ward.objects.get(lga=lga, code="wx2").sort_order == 0
    assert Ward.objects.get(lga=lga, code="LG-X-WARD-ONE").sort_order == 3
    assert len(source["file_sha256"]) == 64


def test_xlsx_numeric_cells_survive_excels_typing():
    """Excel types an all-digit code as a float; `1001.0` would match no parent."""
    rows, _ = parse_upload(_Upload("wards.xlsx", _xlsx([[1001, 2002, "Numeric", "", 4]])))
    assert rows[0]["lga_code"] == "1001"
    assert rows[0]["code"] == "2002"
    assert rows[0]["sort_order"] == "4"


def test_xlsx_blank_rows_are_skipped():
    rows, _ = parse_upload(_Upload("wards.xlsx", _xlsx([["LG-X", "a", "One"], [None, None, None], ["LG-X", "b", "Two"]])))
    assert [r["code"] for r in rows] == ["a", "b"]


def test_xlsx_with_only_a_header_yields_no_rows():
    rows, _ = parse_upload(_Upload("wards.xlsx", _xlsx([])))
    assert rows == []


def test_csv_upload_still_parses_with_a_bom():
    raw = "﻿lga_code,code,name_en\nLG-X,c1,From CSV\n".encode()
    rows, source = parse_upload(_Upload("wards.csv", raw))
    assert rows == [{"lga_code": "LG-X", "code": "c1", "name_en": "From CSV"}]
    assert source["filename"] == "wards.csv"


def test_legacy_xls_is_rejected_with_an_actionable_message():
    with pytest.raises(ValueError, match=r"\.xlsx"):
        parse_upload(_Upload("wards.xls", b"\xd0\xcf\x11\xe0"))


def test_a_file_that_is_neither_spreadsheet_nor_utf8_is_rejected():
    with pytest.raises(ValueError, match="UTF-8"):
        parse_upload(_Upload("wards.csv", b"\xff\xfe\x00bad"))


def test_a_corrupt_xlsx_is_a_validation_error_not_a_500():
    with pytest.raises(ValueError, match="spreadsheet"):
        parse_upload(_Upload("wards.xlsx", b"not a zip file"))
