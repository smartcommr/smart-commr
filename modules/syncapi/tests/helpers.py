"""Shared builders for syncapi service tests."""

import uuid

from forms_engine.tests.factories import FormSchemaFactory

TOOL = "mob05_stakeholder"


def publish_tool(code: str = TOOL, version: int = 1, document=None):
    return FormSchemaFactory(code=code, version=version, document=document or {"type": "object"})


def record(**kw) -> dict:
    base = {"client_uuid": uuid.uuid4(), "tool_code": TOOL, "form_version": 1, "payload": {}, "seq": 0}
    base.update(kw)
    return base
