from collections import defaultdict

from django.core.exceptions import ValidationError
from django.db.models import Prefetch
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from scheduling.models import TimetableVersion
from .models import (CourseOffering, Section, TimetableRequirementApprovalEvent,
                     TimetableRequirementChangeItem, TimetableRequirementChangePlan,
                     TimetableSectionMappingReview)
from .versioned_requirements import (
    _admin, create_requirement_plan, decide_requirement_item, decide_section_mapping,
    get_effective_requirements, propose_section_mapping,
)


def _handle_error(exc):
    if isinstance(exc, PermissionError):
        return Response({'detail': str(exc)}, status=403)
    if isinstance(exc, ValidationError):
        return Response({'detail': exc.message_dict if hasattr(exc, 'message_dict') else exc.messages}, status=400)
    raise exc


def _serialize_item(item):
    return {
        'id': str(item.pk), 'plan_id': str(item.plan_id), 'version_id': str(item.version_id),
        'offering_id': str(item.offering_id), 'section_id': str(item.section_id),
        'section': item.section.name, 'course_code': item.offering.course.code,
        'course_title': item.offering.course.name, 'change_type': item.change_type,
        'current_weekly_periods': item.current_weekly_periods,
        'proposed_weekly_periods': item.proposed_weekly_periods,
        'activity_type': item.activity_type, 'required_block_size': item.required_block_size,
        'source_evidence': item.source_evidence, 'justification': item.justification,
        'status': item.status, 'reviewer_id': str(item.reviewer_id) if item.reviewer_id else None,
        'review_note': item.review_note, 'reviewed_at': item.reviewed_at,
        'created_at': item.created_at,
    }


def _serialize_plan(plan):
    return {
        'id': str(plan.pk), 'version_id': str(plan.version_id), 'title': plan.title,
        'status': plan.status, 'created_by': str(plan.created_by_id),
        'created_at': plan.created_at, 'version_fingerprint': plan.version_fingerprint,
        'items': [_serialize_item(item) for item in plan.items.select_related(
            'section', 'offering__course').all()],
    }


class VersionedRequirementPlans(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        plans = TimetableRequirementChangePlan.objects.all().select_related('created_by').prefetch_related('items__section', 'items__offering__course')
        version_id = request.query_params.get('version_id')
        section_id = request.query_params.get('section_id')
        if version_id:
            plans = plans.filter(version_id=version_id)
        if section_id:
            plans = plans.filter(items__section_id=section_id).distinct()
        status = request.query_params.get('status')
        if status:
            plans = plans.filter(items__status=status).distinct()
        return Response([_serialize_plan(plan) for plan in plans])

    def post(self, request):
        try:
            plan = create_requirement_plan(version_id=request.data.get('version_id'),
                title=request.data.get('title'), items=request.data.get('items'), actor=request.user)
        except (PermissionError, ValidationError) as exc:
            return _handle_error(exc)
        return Response(_serialize_plan(plan), status=201)


class VersionedRequirementPlanAction(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, plan_id, action, item_id=None):
        plan = TimetableRequirementChangePlan.objects.filter(pk=plan_id).first()
        if not plan:
            return Response({'detail': 'Proposal plan not found.'}, status=404)
        try:
            if action == 'preview':
                return Response(requirement_plan_preview(plan))
            if action in {'approve', 'reject', 'clarify'} and item_id:
                normalized = {'approve': 'APPROVE', 'reject': 'REJECT', 'clarify': 'NEEDS_CLARIFICATION'}[action]
                item = decide_requirement_item(item_id=item_id, actor=request.user,
                    action=normalized, note=request.data.get('note'))
                return Response(_serialize_item(item))
            return Response({'detail': 'Unknown proposal action.'}, status=404)
        except (PermissionError, ValidationError) as exc:
            return _handle_error(exc)


def requirement_plan_preview(plan):
    """Read-only totals; slot capacity is reported only when persisted facts exist."""
    version = plan.version
    effective = get_effective_requirements(version.pk)
    base = {row['course_offering_id']: row for row in effective['requirements']}
    proposals = list(plan.items.select_related('section', 'offering__course'))
    sections = defaultdict(lambda: {'section_id': None, 'section': None, 'global_periods': 0,
                                    'approved_periods': 0, 'proposed_periods': 0,
                                    'items': [], 'capacity': None})
    for row in effective['requirements']:
        section = sections[row['section_id']]
        section.update(section_id=row['section_id'])
        offering = CourseOffering.objects.select_related('section').get(pk=row['course_offering_id'])
        section.update(section=offering.section.name,
                       global_periods=section['global_periods'] + row['global_weekly_periods'],
                       approved_periods=section['approved_periods'] + (0 if row['excluded'] else row['effective_weekly_periods']),
                       proposed_periods=section['proposed_periods'] + (0 if row['excluded'] else row['effective_weekly_periods']))
    stale_proposals = []
    faculty_impacts = []
    from .versioned_requirements import _item_stale
    for item in proposals:
        reasons = _item_stale(item, check_version=item.status != TimetableRequirementChangeItem.Status.APPROVED)
        if reasons:
            stale_proposals.append({'item_id': str(item.pk), 'reasons': reasons})
        target = sections[str(item.section_id)]
        current_row = base.get(str(item.offering_id))
        current_effective = (0 if current_row and current_row['excluded'] else
                             current_row['effective_weekly_periods'] if current_row else item.current_weekly_periods)
        proposed = (0 if item.change_type == TimetableRequirementChangeItem.ChangeType.EXCLUDE_FOR_VERSION
                    else item.proposed_weekly_periods)
        target['proposed_periods'] += proposed - current_effective
        target['items'].append({'item_id': str(item.pk), 'course_code': item.offering.course.code,
            'current_global_periods': item.current_weekly_periods,
            'current_approved_periods': current_effective, 'proposed_periods': proposed,
            'period_difference': proposed - current_effective, 'status': item.status,
            'source_evidence': item.source_evidence,
            'practical_block_size_preserved': item.required_block_size})
        delta = proposed - current_effective
        faculty_impacts.extend({'course_offering_id': str(item.offering_id),
            'faculty_id': str(link.faculty_id), 'faculty': link.faculty.name,
            'period_delta_if_approved': delta,
            'note': 'Aggregate period-demand estimate only; no day/slot assignment is implied.'}
            for link in item.offering.faculties.select_related('faculty').all())
    from common.models import TimeSlot
    from faculty.workload import slot_duration_minutes
    from academics.weekly_off import get_section_weekly_off_policy
    from academics.models import SectionWeeklyOffPolicy
    from scheduling.services.source_reservations import reservation_capacity_minutes
    section_objects = {str(row.pk): row for row in Section.objects.filter(
        pk__in=sections.keys()).select_related('semester__session').prefetch_related('weekly_off_policies')}
    slots_by_template = defaultdict(list)
    for slot in TimeSlot.objects.filter(template__institution=version.timetable.institution).select_related('template').order_by('template_id','order'):
        slots_by_template[str(slot.template_id)].append(slot)
    for section_id, summary in sections.items():
        section_obj = section_objects.get(section_id)
        if not section_obj:
            continue
        policy = get_section_weekly_off_policy(section_obj, version.timetable.academic_session, version.timetable.semester)
        weekdays = 4 if policy and policy.policy_type == SectionWeeklyOffPolicy.PolicyType.WEEKLY_OFF else 5
        daily_minutes = max((sum(slot_duration_minutes(slot) for slot in calendar if not slot.is_break)
                             for calendar in slots_by_template.values()), default=0)
        reserved_minutes = reservation_capacity_minutes(version, section_obj.pk, policy)
        capacity_periods = max(0, daily_minutes * weekdays - reserved_minutes) // 60
        summary['persisted_capacity_periods'] = capacity_periods
        summary['capacity_basis'] = 'Persisted reservations only; uncommitted source LIB annotations are excluded.'
        summary['approved_shortage'] = max(0, summary['approved_periods'] - capacity_periods)
        summary['proposed_shortage'] = max(0, summary['proposed_periods'] - capacity_periods)
    return {'read_only': True, 'version_id': str(version.pk), 'status': version.status,
            'effective_requirements': effective, 'sections': list(sections.values()),
            'stale_approved_items': effective['stale_approved_items'],
            'stale_proposals': stale_proposals, 'faculty_impacts': faculty_impacts,
            'capacity_note': 'This preview does not count uncommitted source LIB annotations as persisted reservations; consult the read-only LIB source audit for hypothetical protected capacity.',
            'timetable_entries_modified': False, 'master_data_modified': False}


class VersionSectionMappingReviews(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        rows = TimetableSectionMappingReview.objects.select_related('section', 'version', 'reviewer')
        if request.query_params.get('version_id'):
            rows = rows.filter(version_id=request.query_params['version_id'])
        return Response([{'id': str(row.pk), 'version_id': str(row.version_id),
            'worksheet': row.worksheet, 'section_id': str(row.section_id), 'section': row.section.name,
            'source_evidence': row.source_evidence, 'source_fingerprint': row.source_fingerprint,
            'status': row.status, 'reviewer_id': str(row.reviewer_id) if row.reviewer_id else None,
            'review_note': row.review_note, 'reviewed_at': row.reviewed_at}
            for row in rows])

    def post(self, request):
        try:
            row = propose_section_mapping(version_id=request.data.get('version_id'),
                worksheet=request.data.get('worksheet'), section_id=request.data.get('section_id'),
                source_evidence=request.data.get('source_evidence'),
                source_fingerprint=request.data.get('source_fingerprint'), actor=request.user)
        except (PermissionError, ValidationError, Section.DoesNotExist, TimetableVersion.DoesNotExist) as exc:
            return _handle_error(exc) if isinstance(exc, (PermissionError, ValidationError)) else Response({'detail': str(exc)}, status=400)
        return Response({'id': str(row.pk), 'version_id': str(row.version_id), 'worksheet': row.worksheet,
                         'section_id': str(row.section_id), 'status': row.status}, status=201)


class VersionSectionMappingAction(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, review_id, action):
        try:
            row = decide_section_mapping(review_id=review_id, actor=request.user,
                action={'approve': 'APPROVE', 'reject': 'REJECT', 'clarify': 'NEEDS_CLARIFICATION'}.get(action, ''),
                note=request.data.get('note'), source_fingerprint=request.data.get('source_fingerprint'))
        except (PermissionError, ValidationError) as exc:
            return _handle_error(exc)
        return Response({'id': str(row.pk), 'worksheet': row.worksheet,
                         'section_id': str(row.section_id), 'status': row.status})


class EffectiveRequirementView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, version_id):
        try:
            return Response(get_effective_requirements(version_id))
        except TimetableVersion.DoesNotExist:
            return Response({'detail': 'Timetable version not found.'}, status=404)


class AcademicRequirementHistory(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, item_id):
        events = TimetableRequirementApprovalEvent.objects.filter(requirement_item_id=item_id).select_related('actor')
        return Response([{'id': str(event.pk), 'action': event.action, 'actor_id': str(event.actor_id),
            'actor': event.actor.email, 'note': event.note, 'before_state': event.before_state,
            'after_state': event.after_state, 'created_at': event.created_at} for event in events])


class AcademicMappingHistory(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, review_id):
        events = TimetableRequirementApprovalEvent.objects.filter(mapping_review_id=review_id).select_related('actor')
        return Response([{'id': str(event.pk), 'action': event.action, 'actor_id': str(event.actor_id),
            'actor': event.actor.email, 'note': event.note, 'before_state': event.before_state,
            'after_state': event.after_state, 'created_at': event.created_at} for event in events])
