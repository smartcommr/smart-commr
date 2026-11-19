"""Template filters for the report renderers."""

from django import template

register = template.Library()


@register.filter
def get_item(mapping, key):
    """`{{ row|get_item:col.key }}` — a dict indexed by a loop variable, which Django
    templates cannot otherwise express (the field grids' columns are data)."""
    if isinstance(mapping, dict):
        return mapping.get(key)
    return None
