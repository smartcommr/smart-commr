"""/sync/schemas ships the rendering contract to devices with zero stream
changes (rendering-v1 — the render block rides inside each item's document)."""

import pytest
from django.core.management import call_command

from identity.tests.factories import UserFactory
from syncapi.services import SyncapiService

pytestmark = pytest.mark.django_db


def test_sync_schemas_ship_render_blocks():
    call_command("seed_form_schemas")
    res = SyncapiService.pull_schemas(UserFactory(), None)
    items = res["data"]["items"]
    assert items, "schemas stream is empty"
    by_code = {i["code"]: i for i in items}
    assert by_code["mob02_screening"]["document"]["render"]["mode"] == "wizard"
    assert len(by_code["mob02_screening"]["document"]["render"]["sections"]) == 9
    assert by_code["mob04_community"]["document"]["render"]["mode"] == "sectioned"
    assert by_code["mon01_row_update"]["document"]["render"]["mode"] == "system"
