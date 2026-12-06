"""Roles that may correct attendance records (attendances.admin.yaml; support reads only)."""

from app.common.authorization.enums import StaffRole

CORRECTING_ROLES = frozenset({StaffRole.SUPER_ADMIN, StaffRole.ADMIN, StaffRole.MODERATOR})
