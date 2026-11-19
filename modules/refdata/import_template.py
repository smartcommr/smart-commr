"""
The downloadable `.xlsx` an admin fills in to bulk-load reference data (W-SYS-010/011).

Two sheets. The first is the one they type into — the import's columns, styled and
frozen, no data rows. Where a column names another row by code, the second sheet
lists every valid one and an Excel data-validation dropdown on the first sheet points
at it: geo's `lga_code`/`ward_code` and a health facility's `lga_code` are the columns
nobody can guess, and wards/settlements are never seeded.

`code` may be left blank in any of these — `refdata.services.derive_code` mints one
from the name.

openpyxl is imported lazily (repo convention).
"""

from common.xlsx_import import build_workbook as _build

_COMMON = ["code", "name_en", "name_ha"]

# Geo target -> (data sheet, parent-code column, reference sheet, reference headers).
# The parent column leads, because it is the one an admin must fill in per row.
GEO_SPECS = {
    "ward": ("wards", "lga_code", "lga_codes", ["lga_code", "lga", "state"]),
    "settlement": ("settlements", "ward_code", "ward_codes", ["ward_code", "ward", "lga"]),
}

# Registry kind -> (data sheet, its own attribute columns).
# Health facilities carry an optional LGA, so they get geo's reference sheet too.
REGISTRY_SPECS = {
    "regulatory-authorities": ("regulatory_authorities", ["acronym"]),
    "organizations": ("organizations", ["acronym"]),
    "health-facilities": ("health_facilities", ["facility_type", "lga_code"]),
}

_WIDTHS = {"lga_code": 22, "ward_code": 22, "code": 20, "name_en": 32, "name_ha": 32, "acronym": 14, "facility_type": 24, "sort_order": 12}


def registry_columns(kind: str) -> list[str]:
    """The import columns for a registry, in sheet order (also the header the parser reads)."""
    _, extras = REGISTRY_SPECS[kind]
    return [*_COMMON, *extras, "sort_order"]


def build_workbook(*, sheet_title: str, columns: list[str], reference: dict | None = None, dropdown_column: str | None = None) -> bytes:
    """A styled, empty import sheet, plus an optional reference sheet + dropdown.

    `reference` is {"title", "headers", "rows"}; `dropdown_column` names a column in
    `columns` whose cells become a list validation over the reference sheet's first
    column. The workbook itself is `common.xlsx_import.build_workbook`'s (phase 52).
    """
    references = [{**reference, "dropdown_column": dropdown_column}] if reference is not None else None
    return _build(sheet_title=sheet_title, columns=columns, references=references, widths=_WIDTHS)


def build_import_template(target: str, parents: list[dict]) -> bytes:
    """Geo (ward / settlement). `parents` rows are {"code", "name", "parent"}, in display order."""
    sheet_title, parent_col, ref_title, ref_headers = GEO_SPECS[target]
    return build_workbook(
        sheet_title=sheet_title,
        columns=[parent_col, *_COMMON, "sort_order"],
        reference={"title": ref_title, "headers": ref_headers, "rows": [[r["code"], r["name"], r.get("parent", "")] for r in parents]},
        dropdown_column=parent_col,
    )


def build_registry_template(kind: str, lgas: list[dict] | None = None) -> bytes:
    """A flat registry. `lgas` is only meaningful for health facilities (their optional LGA)."""
    sheet_title, _ = REGISTRY_SPECS[kind]
    columns = registry_columns(kind)
    if "lga_code" not in columns:
        return build_workbook(sheet_title=sheet_title, columns=columns)
    return build_workbook(
        sheet_title=sheet_title,
        columns=columns,
        reference={"title": "lga_codes", "headers": ["lga_code", "lga", "state"], "rows": [[r["code"], r["name"], r.get("parent", "")] for r in (lgas or [])]},
        dropdown_column="lga_code",
    )
