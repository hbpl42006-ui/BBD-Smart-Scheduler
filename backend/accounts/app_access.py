"""Who may use the faculty mobile app, and what each person sees there.

- App roles: Faculty, HOD or Dean (HOD_OR_DEAN_APPROVER), Timetable Coordinator and Super Admin. Every other role,
  and every inactive account, is refused.
- Personal tabs (Home, Week, Workload, reminders): anyone with one of these roles who is linked to a Faculty record.
  They only ever read their own record.
- Browse (read only): HOD, Dean, Timetable Coordinator and Super Admin. The sections they may see are exactly the
  ones the web lets them download as the "all section timetables" PDF (timetable_book._allowed_sections):
  HOD one department, Dean their departments, Timetable Coordinator all (or their departments if set),
  Super Admin all. No new permission rule is made here.
"""
from accounts.models import Role

APP_ROLES = frozenset({Role.FACULTY, Role.HOD_OR_DEAN_APPROVER, Role.TIMETABLE_COORDINATOR, Role.SUPER_ADMIN})
BROWSE_ROLES = frozenset({Role.HOD_OR_DEAN_APPROVER, Role.TIMETABLE_COORDINATOR, Role.SUPER_ADMIN})

APP_REFUSED_MESSAGE = 'This app is for BBD University faculty and staff.'
SCOPE_MISSING_MESSAGE = 'Your HOD or Dean departments are not set yet. Ask the Super Admin to set them on the website.'


def can_use_app(user):
    return bool(user and user.is_active and (user.is_superuser or user.role in APP_ROLES))


def own_faculty(user):
    """The Faculty record linked to this app user, or None."""
    if not can_use_app(user):
        return None
    return getattr(user, 'faculty_profile', None)


def can_browse(user):
    return bool(can_use_app(user) and (user.is_superuser or user.role in BROWSE_ROLES))


def browse_sections(user):
    """Sections this user may browse, or None when the user may not browse (or an HOD/Dean scope is not set)."""
    if not can_browse(user):
        return None
    from scheduling.timetable_book import _allowed_sections  # same rule as the web "all section timetables" PDF
    return _allowed_sections(user)


def role_label(user):
    if user.is_superuser and user.role != Role.SUPER_ADMIN:
        return 'Super Admin'
    if user.role == Role.HOD_OR_DEAN_APPROVER:
        return {'HOD': 'Head of Department', 'DEAN': 'Dean'}.get(user.management_scope, 'HOD or Dean')
    return Role(user.role).label if user.role in Role.values else user.role


def scope_label(user):
    """Short words for what Browse covers, for example "All departments" or "Computer Science & Engineering"."""
    if not can_browse(user):
        return ''
    sections = browse_sections(user)
    if sections is None:
        return ''
    if user.is_superuser or user.role == Role.SUPER_ADMIN or not user.managed_departments.exists():
        return 'All departments'
    return ', '.join(user.managed_departments.order_by('name').values_list('name', flat=True))


def app_access(user):
    """The block the app reads after login and from /api/auth/me/."""
    faculty = own_faculty(user)
    browse = can_browse(user)
    return {
        'allowed': can_use_app(user),
        'has_own_timetable': faculty is not None,
        'can_browse': browse,
        'browse_scope_ready': bool(browse and browse_sections(user) is not None),
        'browse_scope': scope_label(user),
        'role_label': role_label(user),
    }
