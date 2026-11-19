"""A community organization's coded column must hold the code the form may put in it.

See `mobilization/tests/test_coded_columns_fit.py` for the reasoning and the incident.
`CommunityOrgVolunteer.org_type` is filled from MOB-04's `organizations[].org_type`,
which binds `community_org_type`; it sat at `varchar(32)`.

Found by sweeping the option-list bindings against the materializers when the schema
enums were removed — it was in nobody's explicit list, which is the argument for
sweeping as well as listing.
"""

import pytest
from django.core.management import call_command

from projects.models import CommunityOrgVolunteer
from refdata.services import OPTION_CODE_MAX_LENGTH, option_item_codes

pytestmark = pytest.mark.django_db


def test_the_org_type_column_fits_the_whole_vocabulary():
    call_command("seed_option_lists")

    width = CommunityOrgVolunteer._meta.get_field("org_type").max_length
    assert width >= OPTION_CODE_MAX_LENGTH, f"CommunityOrgVolunteer.org_type holds {width} characters"

    too_long = sorted(c for c in option_item_codes(["community_org_type"]).get("community_org_type", set()) if len(c) > width)
    assert not too_long, too_long
