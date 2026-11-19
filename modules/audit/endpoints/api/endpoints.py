"""
Audit API endpoints — thin views only (no business logic).

Pattern:
    serializer validates -> AuditService does the work -> APIResponse.from_service(result)
"""
