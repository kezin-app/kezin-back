ERROR_STATUS: dict[str, int] = {
    "AUDIT_ENTRY_NOT_FOUND": 404,
    # Internal: the port never swallows a failure, so no route returns it yet (audits-design.md).
    "AUDIT_WRITE_FAILED": 500,
}
