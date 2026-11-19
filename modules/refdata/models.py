"""
Geo hierarchy, registries, and option lists — all platform vocabularies (W-SYS-010..014).

Every entry carries code / name (en) / name (ha, optional) / active / sort order
(W-SYS-012). Geo and the flat registries share the ReferenceEntry base; the
option-list registry is the two-table OptionList/OptionItem model (W-SYS-013) so
submissions store immutable item codes, never labels. All models inherit
ModelMixin (UUIDv7 pk, created_at/updated_at/created_by).
"""

from django.db import models

from common.mixins import ModelMixin


class ReferenceEntry(ModelMixin):
    """Common columns for geo nodes and flat registries (W-SYS-012)."""

    code = models.CharField(max_length=64)
    name_en = models.CharField(max_length=200)
    name_ha = models.CharField(max_length=200, blank=True)
    active = models.BooleanField(default=True)
    sort_order = models.PositiveIntegerField(default=0)
    # System rows are seeded and scoring/structure-critical: relabel-only, never deactivated.
    is_system = models.BooleanField(default=False)

    class Meta:
        abstract = True
        ordering = ["sort_order", "name_en"]

    def __str__(self) -> str:
        return f"{self.name_en} ({self.code})"


# --------------------------------------------------------------------------- #
# Geo hierarchy: Country → State → LGA → Ward → Settlement (W-SYS-011)
# on_delete=PROTECT everywhere — referenced geo is deactivated, never hard-deleted.
# --------------------------------------------------------------------------- #
class Country(ReferenceEntry):
    class Meta(ReferenceEntry.Meta):
        verbose_name_plural = "countries"
        constraints = [models.UniqueConstraint(fields=["code"], name="uniq_country_code")]


class State(ReferenceEntry):
    country = models.ForeignKey(Country, on_delete=models.PROTECT, related_name="states")

    class Meta(ReferenceEntry.Meta):
        constraints = [models.UniqueConstraint(fields=["code"], name="uniq_state_code")]


class LGA(ReferenceEntry):
    state = models.ForeignKey(State, on_delete=models.PROTECT, related_name="lgas")

    class Meta(ReferenceEntry.Meta):
        verbose_name = "LGA"
        constraints = [models.UniqueConstraint(fields=["code"], name="uniq_lga_code")]


class Ward(ReferenceEntry):
    lga = models.ForeignKey(LGA, on_delete=models.PROTECT, related_name="wards")

    class Meta(ReferenceEntry.Meta):
        constraints = [models.UniqueConstraint(fields=["lga", "code"], name="uniq_ward_code_per_lga")]


class Settlement(ReferenceEntry):
    ward = models.ForeignKey(Ward, on_delete=models.PROTECT, related_name="settlements")

    class Meta(ReferenceEntry.Meta):
        constraints = [models.UniqueConstraint(fields=["ward", "code"], name="uniq_settlement_code_per_ward")]


# --------------------------------------------------------------------------- #
# Flat registries (own attribute columns) — W-SYS-010
# --------------------------------------------------------------------------- #
class RegulatoryAuthority(ReferenceEntry):
    acronym = models.CharField(max_length=32, blank=True)

    class Meta(ReferenceEntry.Meta):
        verbose_name_plural = "regulatory authorities"
        constraints = [models.UniqueConstraint(fields=["code"], name="uniq_regauth_code")]


class ExternalOrganization(ReferenceEntry):
    acronym = models.CharField(max_length=64, blank=True)

    class Meta(ReferenceEntry.Meta):
        constraints = [models.UniqueConstraint(fields=["code"], name="uniq_extorg_code")]


class HealthFacility(ReferenceEntry):
    facility_type = models.CharField(max_length=100, blank=True)
    lga = models.ForeignKey(LGA, on_delete=models.PROTECT, related_name="health_facilities", null=True, blank=True)

    class Meta(ReferenceEntry.Meta):
        verbose_name_plural = "health facilities"
        constraints = [models.UniqueConstraint(fields=["code"], name="uniq_healthfacility_code")]


# --------------------------------------------------------------------------- #
# Option lists (W-SYS-013): two tables serve every tool-specific vocabulary.
# Submissions store OptionItem.code, so labels/order/translations stay editable.
# --------------------------------------------------------------------------- #
class OptionList(ModelMixin):
    code = models.CharField(max_length=64, unique=True)  # immutable once created
    name = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    allows_other_text = models.BooleanField(default=False)  # list expects a free-text companion
    is_system = models.BooleanField(default=False)
    # Relabel and reorder only: no additions, no retirements (W-SYS-013).
    #
    # Some vocabularies are not really editable, because server logic compares
    # against their exact codes: `QuadrantService._MATRIX` derives a quadrant from
    # influence×interest, `scoring` weights each sanitation status, reporting buckets
    # GESI counts on `male`/`female`, and MOB-19's fixed grid is keyed on the ten
    # sustainability areas. An eleventh option in any of those does not raise — it is
    # silently misfiled, scored zero, or counted as "unspecified", which is the worst
    # way for a vocabulary to be wrong.
    #
    # `is_system` on an *item* already means "relabel-only, cannot be retired". It was
    # not enough on its own: nothing checked it when *adding*, and adding is what
    # breaks these lists. This is the list-level half.
    closed = models.BooleanField(default=False)

    class Meta:
        ordering = ["name"]

    def __str__(self) -> str:
        return f"{self.name} ({self.code})"


class OptionItem(ModelMixin):
    option_list = models.ForeignKey(OptionList, on_delete=models.CASCADE, related_name="items")
    code = models.CharField(max_length=64)  # immutable once referenced by a submission (API-enforced)
    label_en = models.CharField(max_length=200)
    label_ha = models.CharField(max_length=200, blank=True)
    sort_order = models.PositiveIntegerField(default=0)
    active = models.BooleanField(default=True)
    # is_system items are scoring-/quadrant-critical: relabel-only, cannot be deactivated.
    is_system = models.BooleanField(default=False)

    class Meta:
        ordering = ["sort_order", "label_en"]
        constraints = [models.UniqueConstraint(fields=["option_list", "code"], name="uniq_option_item_code")]

    def __str__(self) -> str:
        return f"{self.label_en} ({self.option_list_id}:{self.code})"


class ReferenceDeletion(ModelMixin):
    """A hard-deleted reference row, kept so handsets learn it is gone (W-SYS-012, M-SYS-011).

    `reference_delta` sends a full snapshot only when its high-water moves, and a
    deleted row moves no `updated_at` — so without this a delete would never reach a
    device that was already current, and its picker would keep offering the entry.
    `created_at` is the deletion time; `kind` uses the sync stream's names.
    """

    kind = models.CharField(max_length=32)
    entity_id = models.UUIDField()

    class Meta:
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"deleted {self.kind} {self.entity_id}"
