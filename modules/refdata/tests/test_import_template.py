"""The downloadable geo-import template (W-SYS-011).

Wards and settlements are never seeded, so this workbook is the only practical way
in — and the parent-code column is the one thing an admin cannot guess. These tests
pin the sheet layout the importer reads back and the dropdown that makes it fillable.
"""

import io

import pytest
from openpyxl import load_workbook

from identity.enums import Permission
from identity.tests.factories import UserFactory, user_with_permissions
from refdata.services import GeoImportService

from .factories import LGAFactory, StateFactory, WardFactory

pytestmark = pytest.mark.django_db


def _admin():
    return user_with_permissions(Permission.MANAGE_REFERENCE_DATA)


def _workbook(result: dict):
    return load_workbook(io.BytesIO(result["data"]["bytes"]))


def test_ward_template_carries_the_import_columns_and_lga_reference_sheet():
    admin = _admin()
    lga = LGAFactory(code="LG-1", name_en="Ajingi")
    res = GeoImportService.build_template(admin, "ward")

    assert res["success"] is True
    assert res["data"]["filename"] == "ward-import-template.xlsx"
    assert res["data"]["content_type"] == "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

    wb = _workbook(res)
    assert wb.sheetnames == ["wards", "lga_codes"]
    assert [c.value for c in wb["wards"][1]] == ["lga_code", "code", "name_en", "name_ha", "sort_order"]
    assert wb["wards"].freeze_panes == "A2"
    assert [c.value for c in wb["lga_codes"][1]] == ["lga_code", "lga", "state"]
    assert [c.value for c in wb["lga_codes"][2]] == ["LG-1", "Ajingi", lga.state.name_en]


def test_ward_template_dropdown_points_at_the_reference_sheet():
    admin = _admin()
    LGAFactory(code="LG-1")
    LGAFactory(code="LG-2")
    validations = _workbook(GeoImportService.build_template(admin, "ward"))["wards"].data_validations.dataValidation

    assert len(validations) == 1
    assert validations[0].formula1 == "='lga_codes'!$A$2:$A$3"  # 2 LGAs -> rows 2..3


def test_settlement_template_targets_wards():
    admin = _admin()
    ward = WardFactory(code="WD-1", name_en="Central")
    wb = _workbook(GeoImportService.build_template(admin, "settlement"))

    assert wb.sheetnames == ["settlements", "ward_codes"]
    assert [c.value for c in wb["settlements"][1]] == ["ward_code", "code", "name_en", "name_ha", "sort_order"]
    assert [c.value for c in wb["ward_codes"][2]] == ["WD-1", "Central", ward.lga.name_en]


def test_parent_narrows_the_reference_sheet_to_the_selected_state():
    """An admin looking at Kano should get Kano's LGAs, not all 774."""
    admin = _admin()
    mine, other = StateFactory(), StateFactory()
    LGAFactory(state=mine, code="MINE-1")
    LGAFactory(state=other, code="OTHER-1")

    wb = _workbook(GeoImportService.build_template(admin, "ward", parent_id=mine.id))
    assert [r[0].value for r in wb["lga_codes"].iter_rows(min_row=2)] == ["MINE-1"]


def test_inactive_parents_are_left_out():
    admin = _admin()
    LGAFactory(code="LIVE")
    LGAFactory(code="RETIRED", active=False)
    wb = _workbook(GeoImportService.build_template(admin, "ward"))
    assert [r[0].value for r in wb["lga_codes"].iter_rows(min_row=2)] == ["LIVE"]


def test_no_parents_means_no_dropdown():
    """A fresh install has no wards, so a settlements template has nothing to point at."""
    wb = _workbook(GeoImportService.build_template(_admin(), "settlement"))
    assert wb.sheetnames == ["settlements", "ward_codes"]
    assert len(wb["settlements"].data_validations.dataValidation) == 0


def test_template_requires_manage_permission():
    assert GeoImportService.build_template(UserFactory(), "ward")["error_code"] == "FORBIDDEN"


def test_unknown_target_is_not_found():
    assert GeoImportService.build_template(_admin(), "galaxy")["error_code"] == "NOT_FOUND"


def test_malformed_parent_is_a_validation_error_not_a_crash():
    assert GeoImportService.build_template(_admin(), "ward", parent_id="not-a-uuid")["error_code"] == "VALIDATION_ERROR"


# --------------------------------------------------------------------------- #
# The round trip that matters: a filled-in template imports.
# --------------------------------------------------------------------------- #
def test_a_filled_in_template_parses_and_imports():
    from refdata.import_parse import parse_upload
    from refdata.models import Ward

    admin = _admin()
    lga = LGAFactory(code="LG-RT")
    wb = _workbook(GeoImportService.build_template(admin, "ward"))
    wb["wards"].append(["LG-RT", "", "Round Trip Ward", "", 1])
    bio = io.BytesIO()
    wb.save(bio)

    class _Upload:
        name = "ward-import-template.xlsx"
        content_type = ""

        def read(self):
            return bio.getvalue()

    rows, source = parse_upload(_Upload())
    res = GeoImportService.import_rows(admin, "ward", rows, commit=True, source=source)
    assert res["data"]["created"] == 1
    assert Ward.objects.get(lga=lga).code == "LG-RT-ROUND-TRIP-WARD"


def test_endpoint_streams_the_workbook_as_an_attachment(api_client):
    from identity.tests.factories import DEFAULT_PASSWORD

    admin = user_with_permissions(Permission.MANAGE_REFERENCE_DATA, email="tpl@test.local", password=DEFAULT_PASSWORD)
    LGAFactory(code="LG-1")
    r = api_client.post("/api/v1/auth/token", {"email": admin.email, "password": DEFAULT_PASSWORD}, format="json")
    api_client.credentials(HTTP_AUTHORIZATION="Bearer " + r.data["data"]["access"])

    res = api_client.get("/api/v1/refdata/import/ward/template.xlsx")
    assert res.status_code == 200
    assert res["Content-Type"] == "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    assert res["Content-Disposition"] == 'attachment; filename="ward-import-template.xlsx"'
    assert load_workbook(io.BytesIO(res.content)).sheetnames == ["wards", "lga_codes"]


def test_endpoint_forbidden_without_manage_permission(api_client):
    from identity.tests.factories import DEFAULT_PASSWORD

    UserFactory(email="plain-tpl@test.local", password=DEFAULT_PASSWORD)
    r = api_client.post("/api/v1/auth/token", {"email": "plain-tpl@test.local", "password": DEFAULT_PASSWORD}, format="json")
    api_client.credentials(HTTP_AUTHORIZATION="Bearer " + r.data["data"]["access"])

    res = api_client.get("/api/v1/refdata/import/ward/template.xlsx")
    assert res.status_code == 403
    assert res.data["error_code"] == "FORBIDDEN"
