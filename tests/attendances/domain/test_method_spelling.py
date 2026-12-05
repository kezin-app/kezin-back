from app.modules.attendances.domain.enums import AttendanceMethod
from app.modules.attendances.domain.rules.method_spelling import public_method_name


def test_every_stored_method_has_its_contract_spelling() -> None:
    assert {method: public_method_name(method) for method in AttendanceMethod} == {
        AttendanceMethod.QR: "qr",
        AttendanceMethod.CHECKOFF: "check_off",
        AttendanceMethod.MODERATOR: "moderator",
        AttendanceMethod.AUTHOR: "author",
    }
