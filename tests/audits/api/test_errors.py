from app.modules.audits.api.errors import ERROR_STATUS


def test_audits_registers_its_two_contract_codes() -> None:
    assert ERROR_STATUS == {"AUDIT_ENTRY_NOT_FOUND": 404, "AUDIT_WRITE_FAILED": 500}
