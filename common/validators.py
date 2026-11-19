import re

from django.core.exceptions import ValidationError


def validate_phone_number(value: str) -> None:
    """International format, e.g. +2348012345678."""
    pattern = re.compile(r"^\+?[1-9]\d{6,14}$")
    if not pattern.match(value):
        raise ValidationError("Enter a valid phone number (e.g. +2348012345678).")


# One regex, two enforcers. The web serializers use it through the validator
# below; the published mob02 form schema embeds this exact string as its JSON
# Schema `pattern`, so the device's local mirror and the server agree on what a
# phone number is. Keep it ECMA-262-safe — JSON Schema `pattern` is evaluated by
# the Flutter renderer as well as by Python.
NG_PHONE_PATTERN = r"^0[789][01]\d{8}$"
NG_PHONE_MESSAGE = "Enter a valid 11-digit Nigerian phone number (e.g. 08012345678)."


def validate_ng_phone_number(value: str) -> None:
    """Nigerian 11-digit local format required by the SRD field contracts (e.g. 08012345678)."""
    if not re.match(NG_PHONE_PATTERN, value or ""):
        raise ValidationError(NG_PHONE_MESSAGE)


def validate_optional_ng_phone(value: str) -> None:
    """`validate_ng_phone_number` for a field that is allowed to be empty.

    DRF runs a field's validators on a blank string when `allow_blank=True`, so
    attaching the strict validator to an optional field rejects the very absence
    the field permits. Every optional phone on the platform wants this one.
    """
    if (value or "").strip():
        validate_ng_phone_number(value.strip())


def validate_nuban(value: str) -> None:
    """NUBAN account number: exactly 10 digits (REP-03 `account_number`).

    Length and digits only — the CBN check-digit algorithm needs the bank's
    clearing code, which the payment sheet stores as a free-text bank name rather
    than a coded institution, so validating it here would reject valid accounts.
    """
    if not re.fullmatch(r"\d{10}", value or ""):
        raise ValidationError("Enter a valid 10-digit NUBAN account number.")
