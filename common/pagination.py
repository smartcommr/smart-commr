from rest_framework.pagination import PageNumberPagination


class StandardPagination(PageNumberPagination):
    """Server pagination for all list endpoints (W-UI-002 / W-NFR-001)."""

    page_size = 20
    page_size_query_param = "page_size"
    max_page_size = 200
