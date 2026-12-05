from app.modules.reports.api.errors import ERROR_STATUS

# Statuses of `_errors.md` for the codes `reports_create_report` (story 10-4), `reports_get_case` (10-5) `reports_get_decision` (10-6) `reports_get_automated_decision` (10-8) and the admin case operations (10-16) emit.
EXPECTED = {
    "ADMIN_REPORT_ASSIGNEE_INVALID": 422,
    "ADMIN_REPORT_CASE_CLOSED": 409,
    "CANNOT_REPORT_OWN_CONTENT": 403,
    "REPORT_APPEAL_ALREADY_FILED": 409,
    "REPORT_APPEAL_NOT_ALLOWED": 409,
    "REPORT_APPEAL_SUBJECT_NOT_FOUND": 404,
    "REPORT_APPEAL_WINDOW_CLOSED": 409,
    "REPORT_AUTOMATED_DECISION_NOT_FOUND": 404,
    "REPORT_CASE_NOT_FOUND": 404,
    "REPORT_CATEGORY_NOT_ALLOWED": 422,
    "REPORT_DECISION_NOT_FOUND": 404,
    "REPORT_EVIDENCE_INVALID": 422,
    "REPORT_IMAGE_RIGHTS_TARGET_INVALID": 422,
    "REPORT_OFFLINE_DATE_REQUIRED": 422,
    "REPORT_TARGET_ID_REQUIRED": 422,
    "REPORT_TARGET_NOT_FOUND": 404,
}


def test_reports_registers_the_codes_of_the_stories_built_so_far() -> None:
    assert ERROR_STATUS == EXPECTED
