"""TextChoices for organization. Never inline string constants in models."""

from django.db import models


class EmploymentType(models.TextChoices):
    FULL_TIME = "full_time", "Full-Time"
    CONTRACT = "contract", "Contract"


class ComplianceElement(models.TextChoices):
    """
    The 18 Government-Recognition compliance elements (MOB-03, W-MOB03-020).

    Derived from the MOB-03 field table minus `org_name` — org_name is the
    mandatory onboarding baseline (always supplied before you can proceed), not
    one of the elements you progress toward. (The SRD does not enumerate the 18
    verbatim; this reading is flagged in the Phase 3 decisions log for eHA
    confirmation.) Order matters: it drives the onboarding checklist layout.
    """

    ACRONYM = "acronym", "Acronym"
    REGISTRATION_NUMBER = "registration_number", "Registration number"
    REGISTRATION_DATE = "registration_date", "Registration date"
    REGISTRATION_TYPE = "registration_type", "Registration type"
    BOARD_OF_TRUSTEES = "board_of_trustees", "Board of Trustees"
    EXECUTIVE_LEADERSHIP = "executive_leadership", "Executive leadership"
    GOVERNANCE_DOCUMENTS = "governance_documents", "Governance documents"
    ORGANOGRAM = "organogram", "Organogram"
    REGULATORY_AUTHORITIES = "regulatory_authorities", "Regulatory authorities"
    LICENSES_PERMITS = "licenses_permits", "Licenses & permits"
    UMBRELLA_AFFILIATIONS = "umbrella_affiliations", "Umbrella affiliations"
    SCOPE_OF_OPERATION = "scope_of_operation", "Scope of operation"
    HEAD_OFFICE_ADDRESS = "head_office_address", "Head office address"
    OPERATIONAL_AREAS = "operational_areas", "Operational areas"
    CONTACT_INFO = "contact_info", "Contact information"
    THEMATIC_AREAS = "thematic_areas", "Thematic areas"
    TARGET_POPULATION = "target_population", "Target population"
    ORG_LOGO = "org_logo", "Organization logo"
