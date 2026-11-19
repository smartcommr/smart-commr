"""Spreadsheet import for the flat registries (W-SYS-010).

The geo twin is keyed on a parent's code one level at a time; registries are flat, so
`code` is unique registry-wide and each kind carries its own attribute columns. A
health facility's optional LGA is the only cross-reference.
"""

import io

import pytest
from openpyxl import load_workbook

from identity.enums import Permission
from identity.tests.factories import DEFAULT_PASSWORD, UserFactory, user_with_permissions
from refdata.import_parse import parse_upload
from refdata.import_template import registry_columns
from refdata.models import ExternalOrganization, HealthFacility, RegulatoryAuthority
from refdata.services import RegistryImportService

from .factories import LGAFactory, RegulatoryAuthorityFactory, StateFactory

pytestmark = pytest.mark.django_db

AUTHORITIES = "regulatory-authorities"
FACILITIES = "health-facilities"


def _admin():
    return user_with_permissions(Permission.MANAGE_REFERENCE_DATA)


class _Upload:
    """The slice of Django's UploadedFile that `parse_upload` touches."""

    def __init__(self, name: str, raw: bytes):
        self.name = name
        self.content_type = ""
        self._raw = raw

    def read(self) -> bytes:
        return self._raw


def _xlsx(kind: str, rows: list[list]) -> bytes:
    from openpyxl import Workbook

    wb = Workbook()
    wb.active.append(registry_columns(kind))
    for row in rows:
        wb.active.append(row)
    bio = io.BytesIO()
    wb.save(bio)
    return bio.getvalue()


# --------------------------------------------------------------------------- #
# Validation + commit
# --------------------------------------------------------------------------- #
def test_dry_run_reports_errors_and_writes_nothing():
    admin = _admin()
    rows = [
        {"code": "CAC", "name_en": "Corporate Affairs Commission", "acronym": "CAC"},
        {"code": "X", "name_en": ""},  # missing name
    ]
    res = RegistryImportService.import_rows(admin, AUTHORITIES, rows, commit=False)
    report = res["data"]
    assert (report["valid"], report["error_count"], report["committed"]) == (1, 1, False)
    assert RegulatoryAuthority.objects.count() == 0


def test_commit_writes_entries_with_their_attribute_columns():
    admin = _admin()
    rows = [{"code": "SEC", "name_en": "Securities and Exchange Commission", "acronym": "SEC", "sort_order": "2"}]
    res = RegistryImportService.import_rows(admin, AUTHORITIES, rows, commit=True)
    assert res["data"]["created"] == 1
    entry = RegulatoryAuthority.objects.get(code="SEC")
    assert (entry.acronym, entry.sort_order) == ("SEC", 2)


def test_commit_with_any_error_writes_nothing():
    admin = _admin()
    rows = [{"code": "OK", "name_en": "Fine"}, {"name_en": ""}]
    res = RegistryImportService.import_rows(admin, AUTHORITIES, rows, commit=True)
    assert res["data"]["committed"] is False
    assert RegulatoryAuthority.objects.count() == 0


def test_organizations_are_a_separate_registry():
    admin = _admin()
    res = RegistryImportService.import_rows(admin, "organizations", [{"name_en": "Save the Children", "acronym": "StC"}], commit=True)
    assert res["data"]["created"] == 1
    assert ExternalOrganization.objects.get(acronym="StC").code == "SAVE-THE-CHILDREN"
    assert RegulatoryAuthority.objects.count() == 0


def test_blank_code_is_derived_and_collisions_get_a_suffix():
    admin = _admin()
    rows = [{"name_en": "Ministry of Health"}, {"name_en": "Ministry of Health"}]
    RegistryImportService.import_rows(admin, AUTHORITIES, rows, commit=True)
    assert set(RegulatoryAuthority.objects.values_list("code", flat=True)) == {"MINISTRY-OF-HEALTH", "MINISTRY-OF-HEALTH-2"}


def test_derived_code_avoids_one_already_in_the_database():
    admin = _admin()
    RegulatoryAuthorityFactory(code="MINISTRY-OF-HEALTH", name_en="Ministry of Health")
    RegistryImportService.import_rows(admin, AUTHORITIES, [{"name_en": "Ministry of Health"}], commit=True)
    assert RegulatoryAuthority.objects.filter(code="MINISTRY-OF-HEALTH-2").exists()


def test_an_explicitly_duplicated_code_is_a_row_error():
    """A code the admin typed is theirs — never silently renamed to -2."""
    admin = _admin()
    RegulatoryAuthorityFactory(code="CBN")
    res = RegistryImportService.import_rows(admin, AUTHORITIES, [{"code": "CBN", "name_en": "Central Bank"}], commit=False)
    assert res["data"]["error_count"] == 1
    assert "Duplicate code 'CBN'" in res["data"]["errors"][0]["error"]


def test_duplicate_code_within_one_batch_is_caught():
    admin = _admin()
    rows = [{"code": "DUP", "name_en": "First"}, {"code": "DUP", "name_en": "Second"}]
    res = RegistryImportService.import_rows(admin, AUTHORITIES, rows, commit=False)
    assert (res["data"]["valid"], res["data"]["error_count"]) == (1, 1)


def test_non_numeric_sort_order_is_a_row_error_not_a_crash():
    admin = _admin()
    res = RegistryImportService.import_rows(admin, AUTHORITIES, [{"name_en": "Bad", "sort_order": "second"}], commit=False)
    assert "sort_order" in res["data"]["errors"][0]["error"]


def test_an_overlong_value_is_a_row_error_not_a_database_error():
    """Bulk writes skip full_clean(), so the length guard is what keeps this off a 500."""
    admin = _admin()
    res = RegistryImportService.import_rows(admin, AUTHORITIES, [{"name_en": "x" * 201}], commit=True)
    assert res["data"]["committed"] is False
    assert "longer than 200 characters" in res["data"]["errors"][0]["error"]
    assert RegulatoryAuthority.objects.count() == 0


def test_import_requires_permission():
    assert RegistryImportService.import_rows(UserFactory(), AUTHORITIES, [], commit=False)["error_code"] == "FORBIDDEN"


def test_unknown_registry_is_not_found():
    assert RegistryImportService.import_rows(_admin(), "dragons", [], commit=False)["error_code"] == "NOT_FOUND"


# --------------------------------------------------------------------------- #
# Health facilities: the optional LGA cross-reference
# --------------------------------------------------------------------------- #
def test_facility_lga_code_resolves_to_its_lga():
    admin = _admin()
    lga = LGAFactory(code="LG-HF")
    rows = [{"name_en": "Ajingi PHC", "facility_type": "Primary Health Centre", "lga_code": "LG-HF"}]
    res = RegistryImportService.import_rows(admin, FACILITIES, rows, commit=True)
    assert res["data"]["created"] == 1
    facility = HealthFacility.objects.get()
    assert (facility.lga_id, facility.facility_type) == (lga.id, "Primary Health Centre")


def test_facility_lga_code_is_optional():
    admin = _admin()
    res = RegistryImportService.import_rows(admin, FACILITIES, [{"name_en": "Unassigned Clinic"}], commit=True)
    assert res["data"]["created"] == 1
    assert HealthFacility.objects.get().lga_id is None


def test_unknown_facility_lga_code_is_a_row_error():
    admin = _admin()
    res = RegistryImportService.import_rows(admin, FACILITIES, [{"name_en": "Nowhere Clinic", "lga_code": "NOPE"}], commit=False)
    assert res["data"]["error_count"] == 1
    assert "lga_code='NOPE' not found." in res["data"]["errors"][0]["error"]
    assert HealthFacility.objects.count() == 0


# --------------------------------------------------------------------------- #
# Templates
# --------------------------------------------------------------------------- #
def _wb(result: dict):
    return load_workbook(io.BytesIO(result["data"]["bytes"]))


def test_authority_template_is_a_single_sheet_with_its_own_columns():
    res = RegistryImportService.build_template(_admin(), AUTHORITIES)
    assert res["data"]["filename"] == "regulatory-authorities-import-template.xlsx"
    wb = _wb(res)
    assert wb.sheetnames == ["regulatory_authorities"]
    assert [c.value for c in wb["regulatory_authorities"][1]] == ["code", "name_en", "name_ha", "acronym", "sort_order"]
    assert wb["regulatory_authorities"].freeze_panes == "A2"


def test_facility_template_carries_an_lga_sheet_with_the_dropdown_on_that_column():
    """`lga_code` is the fifth column, so the validation must not be pinned to A."""
    admin = _admin()
    lga = LGAFactory(code="LG-1", name_en="Ajingi")
    wb = _wb(RegistryImportService.build_template(admin, FACILITIES))

    assert wb.sheetnames == ["health_facilities", "lga_codes"]
    ws = wb["health_facilities"]
    assert [c.value for c in ws[1]] == ["code", "name_en", "name_ha", "facility_type", "lga_code", "sort_order"]
    assert [c.value for c in wb["lga_codes"][2]] == ["LG-1", "Ajingi", lga.state.name_en]

    validations = ws.data_validations.dataValidation
    assert len(validations) == 1
    assert validations[0].formula1 == "='lga_codes'!$A$2:$A$2"
    assert str(validations[0].sqref).startswith("E2:")


def test_facility_template_parent_narrows_the_lga_sheet():
    admin = _admin()
    mine, other = StateFactory(), StateFactory()
    LGAFactory(state=mine, code="MINE-1")
    LGAFactory(state=other, code="OTHER-1")
    wb = _wb(RegistryImportService.build_template(admin, FACILITIES, parent_id=mine.id))
    assert [r[0].value for r in wb["lga_codes"].iter_rows(min_row=2)] == ["MINE-1"]


def test_template_requires_manage_permission():
    assert RegistryImportService.build_template(UserFactory(), AUTHORITIES)["error_code"] == "FORBIDDEN"


def test_template_unknown_registry_is_not_found():
    assert RegistryImportService.build_template(_admin(), "dragons")["error_code"] == "NOT_FOUND"


def test_template_malformed_parent_is_a_validation_error():
    assert RegistryImportService.build_template(_admin(), FACILITIES, parent_id="nope")["error_code"] == "VALIDATION_ERROR"


# --------------------------------------------------------------------------- #
# The round trip that matters: a filled-in template imports.
# --------------------------------------------------------------------------- #
def test_a_filled_in_facility_template_parses_and_imports():
    admin = _admin()
    lga = LGAFactory(code="LG-RT")
    wb = _wb(RegistryImportService.build_template(admin, FACILITIES))
    wb["health_facilities"].append(["", "Round Trip Clinic", "", "Dispensary", "LG-RT", 1])
    bio = io.BytesIO()
    wb.save(bio)

    rows, source = parse_upload(_Upload("health-facilities-import-template.xlsx", bio.getvalue()))
    res = RegistryImportService.import_rows(admin, FACILITIES, rows, commit=True, source=source)
    assert res["data"]["created"] == 1
    facility = HealthFacility.objects.get()
    assert (facility.code, facility.lga_id) == ("ROUND-TRIP-CLINIC", lga.id)


def test_xlsx_upload_of_authorities_commits():
    admin = _admin()
    raw = _xlsx(AUTHORITIES, [["", "Federal Reporting Council", "", "FRC", 1], ["NRS", "Nigeria Revenue Service", "", "NRS", 2]])
    rows, source = parse_upload(_Upload("authorities.xlsx", raw))
    res = RegistryImportService.import_rows(admin, AUTHORITIES, rows, commit=True, source=source)
    assert res["data"]["created"] == 2
    assert RegulatoryAuthority.objects.get(acronym="FRC").code == "FEDERAL-REPORTING-COUNCIL"
    assert RegulatoryAuthority.objects.filter(code="NRS").exists()


def test_commit_audits_the_file_provenance():
    """FR-W-011's postcondition, applied to the registry importer."""
    from audit.services import AuditService

    admin = _admin()
    source = {"filename": "authorities.xlsx", "file_sha256": "deadbeef"}
    RegistryImportService.import_rows(admin, AUTHORITIES, [{"name_en": "Audited Body"}], commit=True, source=source)
    metadata = AuditService.search(filters={"entity_type": "refdata.RegulatoryAuthority"})["data"]["results"][0]["metadata"]
    assert metadata["file_sha256"] == "deadbeef"
    assert metadata["import"] == AUTHORITIES


# --------------------------------------------------------------------------- #
# Endpoint wiring — `import` must not be swallowed by the <uuid:entry_id> routes.
# --------------------------------------------------------------------------- #
def _login(api_client, email, *permissions):
    user = user_with_permissions(*permissions, email=email, password=DEFAULT_PASSWORD) if permissions else UserFactory(email=email, password=DEFAULT_PASSWORD)
    r = api_client.post("/api/v1/auth/token", {"email": user.email, "password": DEFAULT_PASSWORD}, format="json")
    api_client.credentials(HTTP_AUTHORIZATION="Bearer " + r.data["data"]["access"])
    return user


def test_template_endpoint_streams_the_workbook(api_client):
    _login(api_client, "reg-tpl@test.local", Permission.MANAGE_REFERENCE_DATA)
    LGAFactory(code="LG-1")
    res = api_client.get(f"/api/v1/refdata/registries/{FACILITIES}/import/template.xlsx")
    assert res.status_code == 200
    assert res["Content-Disposition"] == 'attachment; filename="health-facilities-import-template.xlsx"'
    assert load_workbook(io.BytesIO(res.content)).sheetnames == ["health_facilities", "lga_codes"]


def test_import_endpoint_accepts_an_upload(api_client):
    from django.core.files.uploadedfile import SimpleUploadedFile

    _login(api_client, "reg-imp@test.local", Permission.MANAGE_REFERENCE_DATA)
    upload = SimpleUploadedFile("a.xlsx", _xlsx(AUTHORITIES, [["", "Uploaded Body", "", "UB", 0]]))
    res = api_client.post(f"/api/v1/refdata/registries/{AUTHORITIES}/import?commit=true", {"file": upload}, format="multipart")
    assert res.status_code == 200
    assert res.data["data"]["created"] == 1
    assert RegulatoryAuthority.objects.get(code="UPLOADED-BODY").acronym == "UB"


def test_import_endpoint_forbidden_without_manage_permission(api_client):
    _login(api_client, "reg-plain@test.local")
    res = api_client.post(f"/api/v1/refdata/registries/{AUTHORITIES}/import", {"rows": []}, format="json")
    assert res.status_code == 403
    assert res.data["error_code"] == "FORBIDDEN"


def test_import_endpoint_rejects_a_legacy_xls(api_client):
    from django.core.files.uploadedfile import SimpleUploadedFile

    _login(api_client, "reg-xls@test.local", Permission.MANAGE_REFERENCE_DATA)
    res = api_client.post(
        f"/api/v1/refdata/registries/{AUTHORITIES}/import",
        {"file": SimpleUploadedFile("old.xls", b"\xd0\xcf\x11\xe0")},
        format="multipart",
    )
    assert res.status_code == 400
    assert res.data["error_code"] == "VALIDATION_ERROR"
