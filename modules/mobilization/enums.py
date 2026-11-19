"""
Enumerations for the mobilization tools (MOB-02..19).

TextChoices only — never inline string constants (CLAUDE.md). Multi-enum option
sets that are captured as JSONB arrays (qualifications, trainings, languages,
core/IT skills, applications, engagement strategies) list their canonical codes
here so the form-schema seed and the services agree on one vocabulary.
"""

from django.db import models


# --------------------------------------------------------------------------- #
# MOB-02 — Core Competency Screening
# --------------------------------------------------------------------------- #
class ExperienceBand(models.TextChoices):
    B_1_5 = "1-5", "1–5 years"
    B_5_10 = "5-10", "5–10 years"
    B_10_15 = "10-15", "10–15 years"
    B_15_20 = "15-20", "15–20 years"


class Qualification(models.TextChoices):
    SSCE = "ssce", "SSCE"
    NCE_OND = "nce_ond", "NCE/OND"
    HND_BSC = "hnd_bsc", "HND/BSC"
    POST_GRADUATE = "post_graduate", "Post Graduate"
    OTHERS = "others", "Others"


class Training(models.TextChoices):
    COMMUNITY_MOBILIZATION = "community_mobilization", "Community Mobilization"
    M_AND_E = "m_and_e", "M&E"
    STAKEHOLDER_ENGAGEMENT = "stakeholder_engagement", "Stakeholder Engagement & Management"
    PROGRAM_MANAGEMENT = "program_management", "Program Management"
    REPORT_WRITING = "report_writing", "Report Writing & Documentation"
    STRATEGIC_PLANNING = "strategic_planning", "Strategic Planning"


class Language(models.TextChoices):
    HAUSA = "hausa", "Hausa"
    IGBO = "igbo", "Igbo"
    YORUBA = "yoruba", "Yoruba"
    PIDGIN = "pidgin", "Pidgin English"
    FULFULDE = "fulfulde", "Fulfulde"
    ENGLISH = "english", "English"
    OTHERS = "others", "Others"


class CoreSkill(models.TextChoices):
    IT = "information_technology", "Information Technology"
    IPC = "inter_personal_communication", "Inter-Personal Communication"
    DECISION_MAKING = "decision_making", "Decision Making"
    ANALYTICAL = "analytical_skills", "Analytical Skills"
    PROBLEM_SOLVING = "problem_solving", "Problem Solving"


class ITSkill(models.TextChoices):
    MS_WORD = "ms_word", "MS Word"
    MS_EXCEL = "ms_excel", "MS Excel"
    MS_POWERPOINT = "ms_powerpoint", "MS PowerPoint"


class Application(models.TextChoices):
    KOBO_COLLECT = "kobo_collect", "Kobo Collect"
    COMMCARE = "commcare", "COMM-CARE"
    SURVEY_CTO = "survey_cto", "Survey CTO"
    ODK = "odk", "ODK"
    DHIS = "dhis", "DHIS"


# --------------------------------------------------------------------------- #
# MOB-05 / MOB-06 — Stakeholders & Influence–Interest matrix
# --------------------------------------------------------------------------- #
class Sex(models.TextChoices):
    MALE = "male", "Male"
    FEMALE = "female", "Female"


class AgeCategory(models.TextChoices):
    """The seeded `age_category` vocabulary — codes, not a private scale.

    These values are the option list's item codes verbatim (W-SYS-013: a
    submission stores the code). They used to be a second spelling — "18-24",
    "65+" — invented here while the list the form actually offers said
    `18_24_years`. Nothing reconciled the two, so a stakeholder whose age was
    answered arrived at materialization carrying 13 characters for a column
    holding 8, and the reviewer's approval died as a 500.

    The list is admin-editable (`is_system: false`), so this is the *seeded* set
    rather than a closed one: it is what labels an export, not what a column or a
    serializer is allowed to reject. An age band an admin adds later is a valid
    answer that simply is not named here.
    """

    A_18_24 = "18_24_years", "18–24"
    A_25_34 = "25_34_years", "25–34"
    A_35_44 = "35_44_years", "35–44"
    A_45_54 = "45_54_years", "45–54"
    A_55_64 = "55_64_years", "55–64"
    A_65_PLUS = "65_plus_years", "65+"


class Level(models.TextChoices):
    """Shared influence/interest scale — drives the quadrant."""

    HIGH = "high", "High"
    LOW = "low", "Low"


class Quadrant(models.TextChoices):
    """Influence × Interest quadrant (MOB-06). Derived server-side, never captured."""

    Q1_KEY_PLAYERS = "q1_key_players", "Key Players"  # High influence / High interest
    Q2_KEEP_SATISFIED = "q2_keep_satisfied", "Keep Satisfied"  # High influence / Low interest
    Q3_KEEP_INFORMED = "q3_keep_informed", "Keep Informed"  # Low influence / High interest
    Q4_MONITOR = "q4_monitor", "Monitor"  # Low influence / Low interest


class EngagementStrategy(models.TextChoices):
    MEETINGS = "meetings", "Meetings"
    AWARENESS = "awareness", "Awareness/Sensitization"
    MOBILIZATION = "mobilization", "Mobilization"
    DEMAND_CREATION = "demand_creation", "Demand Creation"
    MEDIA = "media", "Media engagement"
    OTHERS = "others", "Others"


# --------------------------------------------------------------------------- #
# MOB-09 — Community Needs Assessment + deficit scoring
# --------------------------------------------------------------------------- #
class Sector(models.TextChoices):
    """The five scored need sectors (SRD §Needs-Scoring). Order is canonical —
    used as the deterministic sector tie-break when normalized scores are equal."""

    HEALTH = "health", "Health"
    WASH = "wash", "WASH"
    EDUCATION = "education", "Education"
    LIVELIHOOD = "livelihood", "Livelihood"
    PROTECTION = "protection", "Protection"


class YesNo(models.TextChoices):
    YES = "yes", "Yes"
    NO = "no", "No"


class FunctionalStatus(models.TextChoices):
    FUNCTIONAL = "functional", "Functional"
    NON_FUNCTIONAL = "non_functional", "Non-functional"


class Reliability(models.TextChoices):
    RELIABLE = "reliable", "Reliable"
    UNRELIABLE = "unreliable", "Unreliable"


class SanitationLadder(models.TextChoices):
    IMPROVED = "improved", "Improved"
    BASIC = "basic", "Basic"
    LIMITED = "limited", "Limited"
    UNIMPROVED = "unimproved", "Unimproved"
    OPEN_DEFECATION = "open_defecation", "Open defecation"


class WaterSource(models.TextChoices):
    PIPED = "piped", "Piped"
    BOREHOLE = "borehole", "Borehole"
    PROTECTED_WELL = "protected_well", "Protected well"
    UNPROTECTED_WELL = "unprotected_well", "Unprotected well"
    SPRING = "spring", "Spring"
    RAINWATER = "rainwater", "Rainwater"
    VENDOR = "vendor", "Vendor"
    SACHET = "sachet", "Sachet"
    BOTTLED = "bottled", "Bottled"
    SURFACE = "surface", "Surface"
    OTHER = "other", "Other"


class SchoolStatus(models.TextChoices):
    FUNCTIONAL = "functional", "Functional"
    PARTIALLY_FUNCTIONAL = "partially_functional", "Partially Functional"
    NON_FUNCTIONAL = "non_functional", "Non-Functional"
    CLOSED_TEMPORARILY = "closed_temporarily", "Closed Temporarily"
    CLOSED_PERMANENTLY = "closed_permanently", "Closed Permanently"
    UNDER_CONSTRUCTION = "under_construction", "Under Construction"
    UNDER_RENOVATION = "under_renovation", "Under Renovation"
    RELOCATED = "relocated", "Relocated"
    DISASTER_DAMAGED = "disaster_damaged", "Disaster-damaged"


class CommonDisease(models.TextChoices):
    MALARIA = "malaria", "Malaria"
    TB = "tb", "TB"
    HIV_AIDS = "hiv_aids", "HIV/AIDS"
    CHOLERA = "cholera", "Cholera"
    LASSA_FEVER = "lassa_fever", "Lassa Fever"
    MEASLES = "measles", "Measles"
    YELLOW_FEVER = "yellow_fever", "Yellow Fever"
    MENINGITIS = "meningitis", "Meningitis"
    HEPATITIS = "hepatitis", "Hepatitis"


class EconomicActivity(models.TextChoices):
    AGRICULTURE = "agriculture", "Agriculture"
    LIVESTOCK = "livestock", "Livestock"
    FISHING = "fishing", "Fishing"
    TRADING = "trading", "Trading"
    SALARIED = "salaried", "Salaried"
    ARTISAN = "artisan", "Artisan"
    SMALL_BUSINESS = "small_business", "Small Business"
    MINING = "mining", "Mining"
    OIL_GAS = "oil_gas", "Oil & Gas"
    UNEMPLOYED = "unemployed", "Unemployed"
    OTHER = "other", "Other"


class FoodSource(models.TextChoices):
    OWN_CROPS = "own_crops", "Own crops"
    OWN_LIVESTOCK = "own_livestock", "Own livestock"
    FISHING = "fishing", "Fishing/Aquaculture"
    HUNTING = "hunting", "Hunting/Gathering"
    MARKET = "market", "Market purchase"
    FOOD_ASSISTANCE = "food_assistance", "Food assistance"
    SCHOOL_FEEDING = "school_feeding", "School feeding"
    GIFTS = "gifts", "Gifts"


# --------------------------------------------------------------------------- #
# MOB-10 — Needs Prioritization
# --------------------------------------------------------------------------- #
class ImpactLevel(models.TextChoices):
    HIGH = "high", "High"
    MEDIUM = "medium", "Medium"
    LOW = "low", "Low"


class ResourceAvailability(models.TextChoices):
    AVAILABLE = "available", "Available"
    NEED = "need", "Need"


# --------------------------------------------------------------------------- #
# MOB-07 Resources · MOB-11 Problem Tree · MOB-12 Problem Analysis
# --------------------------------------------------------------------------- #
class ResourceStatus(models.TextChoices):
    FUNCTIONAL = "functional", "Functional"
    NON_FUNCTIONAL = "non_functional", "Non-Functional"


class ProblemCategory(models.TextChoices):
    SOCIAL = "social", "Social"
    INSTITUTIONAL = "institutional", "Institutional"
    TECHNICAL = "technical", "Technical"


class PriorityLevel(models.TextChoices):
    HIGH = "high", "High"
    MEDIUM = "medium", "Medium"
    LOW = "low", "Low"


# --------------------------------------------------------------------------- #
# Web-owned plan tools (MOB-08 · MOB-14 · MOB-15) — Phase 10
# --------------------------------------------------------------------------- #
class PlanStatus(models.TextChoices):
    """Web plans autosave as DRAFT; an explicit finalize marks them FINAL.
    Only FINAL plans feed prefill/roll-ups (the web analogue of the review gate)."""

    DRAFT = "draft", "Draft"
    FINAL = "final", "Final"


class ActivityStatus(models.TextChoices):  # MOB-08 action-plan row status
    PLANNED = "planned", "Planned"
    ONGOING = "ongoing", "Ongoing"
    COMPLETED = "completed", "Completed"


class ProgressStatus(models.TextChoices):  # MOB-15 engagement progress
    PENDING = "pending", "Pending"
    ONGOING = "ongoing", "Ongoing"
    COMPLETED = "completed", "Completed"


class MobilizationStrategy(models.TextChoices):  # MOB-14 multi-select
    MEETING = "meeting", "Meeting"
    COMMUNITY_DIALOGUE = "community_dialogue", "Community dialogue"
    SENSITIZATION = "sensitization", "Sensitization"
    ENGAGEMENT = "engagement", "Engagement"
    ADVOCACY = "advocacy", "Advocacy"
    COMMUNICATION = "communication", "Communication"


class EngagementType(models.TextChoices):  # MOB-15 stakeholder type
    GOVERNMENT = "government", "Government"
    NGO = "ngo", "NGO"
    DONOR = "donor", "Donor organisation"
    INDIVIDUAL = "individual", "Individual"


# --------------------------------------------------------------------------- #
# Web-owned plan tools II (MOB-16 · MOB-17 · MOB-18 · MOB-19) — Phase 11
# --------------------------------------------------------------------------- #
class DeploymentChannel(models.TextChoices):  # MOB-16 communication_channels multi
    RADIO = "radio", "Radio"
    TELEVISION = "television", "Television"
    SMS = "sms", "SMS"
    PHONE_CALL = "phone_call", "Phone Call"
    WHATSAPP = "whatsapp", "WhatsApp"
    COMMUNITY_MEETING = "community_meeting", "Community Meeting"
    RELIGIOUS_LEADER = "religious_leader", "Religious Leader"
    TRADITIONAL_LEADER = "traditional_leader", "Traditional Leader"
    COMMUNITY_HEALTH_WORKER = "community_health_worker", "Community Health Worker"
    DOOR_TO_DOOR = "door_to_door", "Door-to-Door"
    OTHER = "other", "Other"


class CommsChannel(models.TextChoices):  # MOB-17 channels multi
    RADIO = "radio", "Radio"
    TELEVISION = "television", "Television"
    PHONE_CALLS = "phone_calls", "Phone Calls"
    SMS = "sms", "SMS"
    WHATSAPP = "whatsapp", "WhatsApp"
    SOCIAL_MEDIA = "social_media", "Social Media"
    COMMUNITY_MEETINGS = "community_meetings", "Community Meetings"
    TRADITIONAL_LEADERS = "traditional_leaders", "Traditional Leaders"
    RELIGIOUS_LEADERS = "religious_leaders", "Religious Leaders"
    COMMUNITY_HEALTH_WORKER = "community_health_worker", "Community Health Worker"


class CommsLanguage(models.TextChoices):  # MOB-17 languages multi
    ENGLISH = "english", "English"
    HAUSA = "hausa", "Hausa"
    OTHERS = "others", "Others"


class MessageFrequency(models.TextChoices):  # MOB-17 message_frequency
    DAILY = "daily", "Daily"
    WEEKLY = "weekly", "Weekly"
    MONTHLY = "monthly", "Monthly"
    QUARTERLY = "quarterly", "Quarterly"
    SEMI_ANNUAL = "semi_annual", "Semi-Annual"
    ANNUAL = "annual", "Annual"


class ReadinessStatus(models.TextChoices):  # MOB-19 per-area readiness
    YES = "yes", "Yes"
    PARTLY = "partly", "Partly"
    NO = "no", "No"


# --------------------------------------------------------------------------- #
# MOB-13 — Detailed Implementation Plan (DIP) micro-planning — Phase 12
# --------------------------------------------------------------------------- #
class DIPRoundType(models.TextChoices):
    IPD = "ipd", "IPD"
    SIPD = "sipd", "SIPD"
    MOP_UP = "mop_up", "Mop-up"


class DIPStatus(models.TextChoices):
    """Web planner approval flow (W-MOB13-020). Only APPROVED plans reach the
    mobile 'My Schedule' inbox stream (W-MOB13-030)."""

    DRAFT = "draft", "Draft"
    SUBMITTED = "submitted", "Submitted"
    APPROVED = "approved", "Approved"


class DIPTransport(models.TextChoices):
    WALK = "walk", "Walk"
    MOTORCYCLE = "motorcycle", "Motorcycle"
    CAR = "car", "Car"
    KEKE_NAPEP = "keke_napep", "Keke napep"
    JEEP = "jeep", "Jeep"
    BOAT = "boat", "Boat"


class MarketType(models.TextChoices):  # MOB-13 place-listing market cadence
    WEEKLY = "weekly", "Weekly"
    DAILY = "daily", "Daily"
    EVENING = "evening", "Evening"


class SignOffRole(models.TextChoices):  # MOB-13 approval sign-off roles
    TEAM_SUPERVISOR = "team_supervisor", "Team Supervisor"
    GROUP_SUPERVISOR = "group_supervisor", "Group Supervisor"
    WFP = "wfp", "WFP"


# --------------------------------------------------------------------------- #
# Mobile tool codes owned by this module (the string a submission stores in
# `tool_code`; the published schema code on /sync/schemas).
# --------------------------------------------------------------------------- #
MOB13_DAY_PLAN_TOOL = "mob13_day_plan"  # MOB-13 field-captured day plan, attached to a web DIP header (W-MOB13-050)
MOB13_DAY_OUTCOME_TOOL = "mob13_day_outcome"  # MOB-13 day outcome, a row-delta-style system tool (W-MOB13-060)

#: The option list a day outcome's reason code is checked against (W-SYS-013).
DAY_OUTCOME_REASONS_LIST = "day_outcome_reasons"

#: `Submission.reason_code` on an auto-applied outcome carrier (the MON-01 precedent).
REASON_AUTO_APPLIED_DAY_OUTCOME = "AUTO_APPLIED_DAY_OUTCOME"


class DayOutcomeStatus(models.TextChoices):
    """What became of a planned day, recorded by the team after it (W-MOB13-060,
    M-MOB13-030). Blank on the row means "not yet recorded"; `not_reported` and
    `upcoming` are derived from the date, never stored."""

    ACHIEVED = "achieved", "Achieved"
    PARTIALLY_ACHIEVED = "partially_achieved", "Partially achieved"
    NOT_ACHIEVED = "not_achieved", "Not achieved"


#: Derived implementation states (never stored) — see `DIPService._derived_day_status`.
DAY_STATUS_NOT_REPORTED = "not_reported"
DAY_STATUS_UPCOMING = "upcoming"


class IndicatorFact(models.TextChoices):
    """Approved facts mobilization contributes to the CoMM-R indicator framework
    (phase 58). Indicator codes and disaggregation live in `reporting.indicators`;
    these are this module's own names for what it counted."""

    NEEDS_IDENTIFIED = "needs_identified", "Needs identified (MOB-10)"
    ACTION_PLAN = "action_plan", "Action plan finalized (MOB-08)"
    HF_FUNCTIONAL = "hf_functional", "Community with a functional health facility (MOB-09)"
    HEALTH_WORKERS = "health_workers", "Community with health workers (MOB-09)"
    WATER_SOURCE = "water_source", "Community with safe water, by source (MOB-09)"
    SCHOOLS_FUNCTIONAL = "schools_functional", "Community with a functional school (MOB-09)"
    SCHOOL_STATUS = "school_status", "Community by school status (MOB-09)"
    TEACHERS = "teachers", "Community with teachers (MOB-09)"
    VULNERABLE_HOUSEHOLDS = "vulnerable_households", "Community with vulnerable households (MOB-09)"
    PROTECTION_ISSUES = "protection_issues", "Community with protection issues (MOB-09)"
    STAKEHOLDER = "stakeholder", "Stakeholder identified, by sex (MOB-05)"
    STAKEHOLDER_ENGAGED = "stakeholder_engaged", "Stakeholder engaged (MOB-15)"
    ADVOCACY_TOUCHPOINT = "advocacy_touchpoint", "Advocacy meeting, visit, memo or event (MOB-15)"
    AWARENESS_CAMPAIGN = "awareness_campaign", "Awareness campaign (MOB-17)"
