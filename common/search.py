"""
The one free-text search every list endpoint applies (phase 52).

`search_q("amina kano", ["first_name", "last_name", "email"])` matches a row when
**every word** appears in **some** field — so "amina yusuf" finds the user whose
first name is Amina and last name Yusuf, which a single `icontains` over one field
never could. Words are case-insensitive substrings.
"""

from django.db.models import Q

#: The query parameter names every list endpoint whitelists from `request.query_params`.
SEARCH_PARAM = "search"


def search_q(text, fields) -> Q:
    """`Q` for a search box's text over `fields` (empty text → match everything)."""
    query = Q()
    for word in str(text or "").split():
        any_field = Q()
        for field in fields:
            any_field |= Q(**{f"{field}__icontains": word})
        query &= any_field
    return query


def list_filters(query_params, keys) -> dict:
    """Whitelist a list endpoint's query parameters into the plain dict a service
    takes (services never see a request)."""
    return {key: query_params.get(key) for key in keys if query_params.get(key)}


def matches(text, *values) -> bool:
    """In-memory twin of `search_q`, for lists a service builds as Python dicts:
    every word in some value."""
    haystack = " ".join(str(v or "") for v in values).casefold()
    return all(word.casefold() in haystack for word in str(text or "").split())
