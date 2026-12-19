from collections import defaultdict

from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from common.permissions import GenerationPermission
from faculty.models import Faculty, FacultyWorkloadPolicy, FacultyWorkloadOverride


def _policy_payload():
    from common.models import TimeSlot
    from faculty.models import FacultyAvailability
    from scheduling.models import TimetableVersion
    from faculty.workload import MAX_DAILY_TEACHING_MINUTES, MAX_CONSECUTIVE_TEACHING_MINUTES, workload_limits_by_faculty

    faculty_rows = list(Faculty.objects.filter(active=True)
                        .select_related('department__institution')
                        .order_by('name', 'initials'))
    latest_by_institution = {}
    for version in TimetableVersion.objects.filter(status=TimetableVersion.Status.PUBLISHED).select_related(
            'timetable__institution').order_by('-published_at', '-version_no'):
        latest_by_institution.setdefault(version.timetable.institution_id, version)

    weekly = defaultdict(int)
    available_days = {}
    for faculty in faculty_rows:
        version = latest_by_institution.get(faculty.department.institution_id)
        if version:
            for block, in version.entries.filter(faculty_assignments__faculty=faculty).exclude(
                    entry_type='LIBRARY').values_list('block_length'):
                weekly[str(faculty.pk)] += block
        slots = list(TimeSlot.objects.filter(template__institution=faculty.department.institution,
                                             is_break=False))
        unavailable = {(row.weekday, str(row.time_slot_id)) for row in FacultyAvailability.objects.filter(
            faculty=faculty, is_available=False)}
        available_days[str(faculty.pk)] = sum(
            any((day, str(slot.pk)) not in unavailable for slot in slots) for day in range(5))

    policy = FacultyWorkloadPolicy.objects.first()
    overrides = list(FacultyWorkloadOverride.objects.select_related('faculty').order_by('faculty__name'))
    effective_limits = workload_limits_by_faculty(row.pk for row in faculty_rows)
    return {
        'limits_enforced': True,
        'max_daily_minutes': MAX_DAILY_TEACHING_MINUTES,
        'max_consecutive_minutes': MAX_CONSECUTIVE_TEACHING_MINUTES,
        'max_daily_hours': MAX_DAILY_TEACHING_MINUTES / 60,
        'max_consecutive_hours': MAX_CONSECUTIVE_TEACHING_MINUTES / 60,
        'message': 'Hard limits: 5 teaching hours per day and 3 consecutive clock hours. All lecture, practical, online and hybrid assignments count together. Weekly limits are unchanged.',
        'historical_defaults': ({
            'max_daily_periods': policy.max_daily_periods,
            'max_consecutive_periods': policy.max_consecutive_periods,
            'max_daily_minutes': policy.max_daily_minutes,
            'max_consecutive_minutes': policy.max_consecutive_minutes,
        } if policy else None),
        'historical_overrides': [{
            'faculty_id': str(row.faculty_id),
            'faculty_name': row.faculty.name or row.faculty.initials or row.faculty.employee_code,
            'enabled': row.enabled,
            'max_daily_periods': row.max_daily_periods,
            'max_consecutive_periods': row.max_consecutive_periods,
            'max_daily_minutes': row.max_daily_minutes,
            'max_consecutive_minutes': row.max_consecutive_minutes,
        } for row in overrides],
        'faculty': [{
            'id': str(row.pk),
            'name': row.name or row.initials or row.employee_code or 'Unnamed faculty',
            'published_weekly_periods': weekly[str(row.pk)],
            'available_days': available_days[str(row.pk)],
            'max_daily_minutes': effective_limits[str(row.pk)][0],
            'max_consecutive_minutes': effective_limits[str(row.pk)][1],
        } for row in faculty_rows],
    }


class FacultyWorkloadPolicyView(APIView):
    permission_classes = [IsAuthenticated, GenerationPermission]

    def get(self, request):
        return Response(_policy_payload())

    def put(self, request):
        return Response({'detail': 'Institutional daily and consecutive workload limits are fixed at 5 clock hours and 3 clock hours. Weekly limits are separate.'},
                        status=410)


class FacultyWorkloadOverrideView(APIView):
    permission_classes = [IsAuthenticated, GenerationPermission]

    def post(self, request):
        return Response({'detail': 'Individual overrides cannot raise or modify the institutional 5-hour daily / 3-hour consecutive hard limits.'},
                        status=410)
