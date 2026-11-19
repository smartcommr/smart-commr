"""An attendance row's coded column must hold the code the form may put in it.

The mobilization sibling of this test (`mobilization/tests/test_coded_columns_fit.py`)
carries the reasoning and the incident that prompted it. This is the monitoring half:
`AttendanceRow.sex` is filled from MON-04's `attendees[].sex`, which binds the `sex`
option list, and it sat at `varchar(10)` — wide enough only for today's two codes.

It lives here rather than in that file because `mobilization` may not import
`monitoring` (import-linter layers), and the invariant belongs beside the column.
"""

import pytest
from django.core.management import call_command

from monitoring.models import AttendanceRow
from refdata.services import OPTION_CODE_MAX_LENGTH, option_item_codes

pytestmark = pytest.mark.django_db


def test_the_attendance_sex_column_fits_the_whole_sex_vocabulary():
    call_command("seed_option_lists")

    width = AttendanceRow._meta.get_field("sex").max_length
    assert width >= OPTION_CODE_MAX_LENGTH, (
        f"AttendanceRow.sex holds {width} characters. The `sex` option list is admin-editable "
        f"(W-SYS-013) and no schema enum pins it any more, so a longer code added tomorrow would "
        f"land as a DataError at approval rather than a validation error a reviewer can read."
    )

    too_long = sorted(c for c in option_item_codes(["sex"]).get("sex", set()) if len(c) > width)
    assert not too_long, too_long
