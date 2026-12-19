"""Version-scoped, read-only evidence bridge for Academic Reconciliation."""
import hashlib
import json
from pathlib import Path

from django.conf import settings
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from academics.models import CourseOffering, Section, TimetableRequirementChangeItem, TimetableSectionMappingReview
from academics.versioned_requirements import _admin
from faculty.workload import version_schedule_fingerprint
from scheduling.models import TimetableSourceReservation, TimetableVersion
from scheduling.solver.service import preflight_generation


REPORT = Path(settings.BASE_DIR).parent / 'artifacts' / 'v5_academic_lib_conflict_decision_package_2026-10-15.json'
SUPPORTED_TABS = {'summary', 'lib', 'academic', 'mapping', 'faculty', 'capacity'}


def report_freshness(report, version):
    workbook = Path(report['source_workbook'])
    if not workbook.is_file():
        return ['Official workbook is unavailable.']
    checksum = hashlib.sha256()
    with workbook.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            checksum.update(chunk)
    problems = []
    if checksum.hexdigest() != report['workbook_sha256']:
        problems.append('Official workbook changed since the audit.')
    if version_schedule_fingerprint(version) != report['version_fingerprint']:
        problems.append('Timetable allocations changed since the audit.')
    baseline = report['baseline']
    if version.status != baseline['status'] or version.entries.count() != baseline['entries']:
        problems.append('Target version status or entry count changed.')
    if CourseOffering.objects.count() != baseline['course_offerings']:
        problems.append('Global CourseOffering count changed.')
    master_rows = list(CourseOffering.objects.order_by('pk').values(
        'id', 'section_id', 'course_id', 'weekly_periods', 'default_class_type',
        'required_block_size', 'active', 'updated_at'))
    master_hash = hashlib.sha256(json.dumps(master_rows, sort_keys=True, default=str).encode()).hexdigest()
    if master_hash != baseline.get('course_offering_fingerprint'):
        problems.append('CourseOffering master configuration changed.')
    if TimetableSourceReservation.objects.filter(version=version).count() != baseline['persisted_lib_reservations']:
        problems.append('Persisted LIB reservations changed.')
    if TimetableRequirementChangeItem.objects.filter(version=version).count() != baseline['existing_proposals']:
        problems.append('Version-scoped requirement proposals changed.')
    if TimetableSectionMappingReview.objects.filter(version=version).count() != baseline['existing_mapping_reviews']:
        problems.append('Version-scoped section mappings changed.')
    for mapping in report['section_mappings']:
        candidate = mapping.get('candidate_section') or {}
        section = Section.objects.filter(pk=candidate.get('uuid')).select_related('semester__session', 'program').first()
        if not section or section.name != candidate.get('name') or section.program.code != candidate.get('program') or section.semester.name != candidate.get('semester') or section.semester.session.name != candidate.get('session'):
            problems.append(f"Candidate section identity changed for {mapping['worksheet']}.")
    return problems


def page_rows(request, rows, filter_fields):
    filtered = list(rows)
    for query, field in filter_fields.items():
        value = request.query_params.get(query, '').strip().casefold()
        if value:
            filtered = [row for row in filtered if value in str(row.get(field, '')).casefold()]
    search = request.query_params.get('search', '').strip().casefold()
    if search:
        filtered = [row for row in filtered if search in json.dumps(row, default=str).casefold()]
    try:
        page = max(1, int(request.query_params.get('page', '1')))
        size = min(100, max(1, int(request.query_params.get('page_size', '20'))))
    except ValueError:
        return None
    start = (page - 1) * size
    return {'count': len(filtered), 'page': page, 'page_size': size,
            'results': filtered[start:start + size], 'has_next': start + size < len(filtered)}


class AcademicDecisionCenter(APIView):
    permission_classes = [IsAuthenticated]
    http_method_names = ['get', 'head', 'options']

    def get(self, request, version_id, tab):
        if not _admin(request.user):
            return Response({'code': 'ACADEMIC_ADMIN_REQUIRED', 'detail': 'Academic administrator access is required.'}, status=403)
        if tab not in SUPPORTED_TABS:
            return Response({'code': 'UNKNOWN_DECISION_TAB', 'detail': 'Unknown decision tab.'}, status=404)
        version = TimetableVersion.objects.select_related('timetable').filter(pk=version_id).first()
        if not version:
            return Response({'code': 'UNKNOWN_VERSION', 'detail': 'Timetable version not found.'}, status=404)
        if not REPORT.is_file():
            return Response({'code': 'SOURCE_AUDIT_UNAVAILABLE', 'detail': 'Verified source audit has not been generated.'}, status=503)
        try:
            report = json.loads(REPORT.read_text(encoding='utf-8'))
        except (OSError, ValueError, KeyError):
            return Response({'code': 'SOURCE_AUDIT_INVALID', 'detail': 'Verified source audit cannot be read.'}, status=503)
        if report.get('version_id') != str(version.pk):
            return Response({'code': 'AUDIT_VERSION_MISMATCH', 'detail': 'No verified audit for this version.'}, status=404)
        freshness = report_freshness(report, version)
        provenance = {'kind': 'SOURCE_AUDIT_SNAPSHOT', 'workbook_sha256': report['workbook_sha256'],
                      'version_fingerprint': report['version_fingerprint'], 'stale': bool(freshness),
                      'stale_reasons': freshness, 'persisted': False}
        if tab != 'summary' and freshness:
            return Response({'code': 'STALE_EVIDENCE', 'detail': 'Refresh the source audit before review.',
                             'provenance': provenance}, status=409)
        if tab == 'summary':
            live = preflight_generation(version, {'mode': 'REBUILD_UNLOCKED'})
            counts = {}
            for error in live['errors']:
                counts[error['code']] = counts.get(error['code'], 0) + 1
            current_shortage = sum(max(0, error.get('required_periods', 0) - error.get('available_periods', 0))
                                   for error in live['errors'] if error['code'] == 'SECTION_WEEKLY_CAPACITY_EXCEEDED')
            lib = report['lib_overlap']
            return Response({'version_id': str(version.pk), 'provenance': provenance,
                'live_database': {'status': version.status, 'entries': version.entries.count(),
                    'persisted_lib_reservations': TimetableSourceReservation.objects.filter(version=version).count(),
                    'preflight_valid': live['valid'], 'preflight_errors_by_code': counts,
                    'current_section_shortage_periods': current_shortage,
                    'pending_requirement_items': TimetableRequirementChangeItem.objects.filter(
                        version=version, status='PENDING').count()},
                'source_audit': {'official_lib_cells': lib['official_grid_cells'],
                    'mapped_lib_cells': lib['mapped_cells'], 'unresolved_lib_cells': lib['unresolved_cells'],
                    'conflicting_entries': lib['unique_conflicting_entries']},
                'hypothetical': {'lib_protected_shortage': report['capacity_scenarios']['B_official_mapped_LIB_hypothetical']['section_shortage_total'],
                    'all_eight_corrections_shortage': report['capacity_scenarios']['C_all_eight_corrections_hypothetical']['section_shortage_total']},
                'generation_ready': False})
        if tab == 'lib':
            rows = report['lib_overlap']['conflicting_entries']
            fields = {'section': 'section', 'day': 'day', 'course': 'course',
                      'type': 'entry_type', 'status': 'classification'}
        elif tab == 'academic':
            rows = report['academic_requirements']
            fields = {'section': 'section', 'course': 'course_code', 'status': 'classification'}
        elif tab == 'mapping':
            rows = report['section_mappings']
            fields = {'worksheet': 'worksheet', 'status': 'classification'}
        elif tab == 'faculty':
            rows = report['faculty_workload']
            fields = {'faculty': 'faculty'}
        else:
            rows = report['capacity_scenarios']['sections']
            fields = {'section': 'section'}
        paged = page_rows(request, rows, fields)
        if paged is None:
            return Response({'code': 'INVALID_PAGINATION', 'detail': 'page and page_size must be integers.'}, status=400)
        return Response({'version_id': str(version.pk), 'tab': tab, 'provenance': provenance,
                         'scenarios_validated': False, **paged})
