"""How a stored method is spelled outside the table (D-ATT-3): the table stores `checkoff`, the
event payloads and the API spell it `check_off`."""

from app.modules.attendances.domain.enums import AttendanceMethod

_PUBLIC_NAMES = {
    AttendanceMethod.QR: "qr",
    AttendanceMethod.CHECKOFF: "check_off",
    AttendanceMethod.MODERATOR: "moderator",
    AttendanceMethod.AUTHOR: "author",
}


def public_method_name(method: AttendanceMethod) -> str:
    return _PUBLIC_NAMES[method]
