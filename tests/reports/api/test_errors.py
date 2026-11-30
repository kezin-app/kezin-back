from app.modules.reports.api.errors import ERROR_STATUS


def test_reports_registers_no_error_code_before_its_first_route() -> None:
    assert ERROR_STATUS == {}
