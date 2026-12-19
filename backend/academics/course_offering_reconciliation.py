from collections import defaultdict

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from accounts.models import Role
from faculty.models import CourseOfferingFaculty
from scheduling.models import ScheduleEntry, TimetableVersion
from scheduling.services.audit import record as record_audit

from .models import (
    CourseOffering,
    CourseOfferingReconciliationItem,
    CourseOfferingReconciliationPlan,
)


ADMIN_ROLES = {Role.SUPER_ADMIN, Role.ACADEMIC_ADMIN}


def is_academic_admin(user):
    return bool(user and user.is_authenticated and (user.is_superuser or user.role in ADMIN_ROLES))


def _identity(offering):
    return {
        'id': str(offering.pk),
        'section_id': str(offering.section_id),
        'section': offering.section.name,
        'course_id': str(offering.course_id),
        'course': offering.course.code,
        'activity_type': offering.default_class_type,
        'weekly_periods': offering.weekly_periods,
        'active': offering.active,
        'required_block_size': offering.required_block_size,
        'allow_remainder_period': offering.allow_remainder_period,
        'room_type_requirement': offering.room_type_requirement,
        'preferred_room_id': str(offering.preferred_room_id) if offering.preferred_room_id else None,
        'faculty': [
            {'faculty_id': str(row['faculty_id']), 'name': row['faculty__name'], 'role': row['role']}
            for row in CourseOfferingFaculty.objects.filter(course_offering=offering)
            .select_related('faculty').order_by('faculty_id')
            .values('faculty_id', 'faculty__name', 'role')
        ],
    }


def _schedule_snapshot(offering):
    versions = list(TimetableVersion.objects.filter(timetable__semester_id=offering.semester_id)
                    .order_by('timetable_id', 'version_no').values('id', 'version_no', 'status'))
    rows = list(ScheduleEntry.objects.filter(course_offering=offering)
                .select_related('version').order_by('version_id', 'id')
                .values('id', 'version_id', 'version__version_no', 'version__status', 'block_length'))
    return {
        'entry_ids': [str(row['id']) for row in rows],
        'scheduled_periods_by_version': _scheduled_periods(rows, versions),
    }


def _scheduled_periods(rows, versions=()):
    periods = defaultdict(lambda: {'version_id': None, 'version_no': None, 'status': None, 'periods': 0, 'entries': 0})
    for version in versions:
        key = str(version['id'])
        periods[key].update(version_id=key, version_no=version['version_no'], status=version['status'])
    for row in rows:
        key = str(row.get('version_id'))
        bucket = periods[key]
        bucket.update(version_id=key, version_no=row.get('version__version_no'), status=row.get('version__status'))
        bucket['periods'] += row.get('block_length') or 0
        bucket['entries'] += 1
    return dict(periods)


def offering_reconciliation_report(section_ids=None):
    """Read-only report; scheduled periods are tallied per timetable version."""
    qs = CourseOffering.objects.select_related('section', 'course', 'preferred_room').order_by(
        'section__name', 'course__code', 'default_class_type', 'id'
    )
    if section_ids:
        qs = qs.filter(section_id__in=section_ids)
    rows = []
    for offering in qs:
        identity = _identity(offering)
        schedule = _schedule_snapshot(offering)
        scheduled = schedule['scheduled_periods_by_version']
        version_status = {
            version_id: ('OVER_SCHEDULED' if summary['periods'] > offering.weekly_periods
                         else 'UNDER_SCHEDULED' if summary['periods'] < offering.weekly_periods
                         else 'MATCH')
            for version_id, summary in scheduled.items()
        }
        rows.append({**identity, **schedule, 'schedule_status_by_version': version_status})
    return rows


def _current_snapshot(offering):
    return {**_identity(offering), **_schedule_snapshot(offering)}


def create_plan(*, title, items, actor):
    if not is_academic_admin(actor):
        raise PermissionError('Only an academic administrator may create a reconciliation proposal.')
    if not title or not items:
        raise ValidationError('A proposal title and at least one offering change are required.')
    with transaction.atomic():
        plan = CourseOfferingReconciliationPlan.objects.create(title=title, created_by=actor)
        for data in items:
            if data.get('action') != CourseOfferingReconciliationItem.Action.DEACTIVATE:
                raise ValidationError('Only explicit DEACTIVATE proposals are currently supported; records are never deleted.')
            rationale = str(data.get('rationale') or '').strip()
            evidence = data.get('evidence')
            if not rationale or not isinstance(evidence, dict) or not evidence:
                raise ValidationError('Every proposed change requires a rationale and source evidence object.')
            try:
                offering = CourseOffering.objects.select_for_update().select_related('section', 'course', 'preferred_room').get(pk=data['offering_id'])
            except (CourseOffering.DoesNotExist, ValueError, TypeError) as exc:
                raise ValidationError(f"Unknown or invalid CourseOffering id: {data.get('offering_id')}") from exc
            CourseOfferingReconciliationItem.objects.create(
                plan=plan, offering=offering, action=data['action'], rationale=rationale,
                evidence=evidence, before_snapshot=_current_snapshot(offering),
            )
        return plan


@transaction.atomic
def decide_item(*, item, actor, decision, note):
    if not is_academic_admin(actor):
        raise PermissionError('Only an academic administrator may decide a proposed offering change.')
    item = CourseOfferingReconciliationItem.objects.select_for_update().select_related('plan').get(pk=item.pk)
    if item.plan.status != CourseOfferingReconciliationPlan.Status.DRAFT:
        raise ValidationError('The proposal is no longer open for review.')
    if actor.pk == item.plan.created_by_id:
        raise PermissionError('The proposal creator cannot approve or reject their own proposal.')
    if decision not in (CourseOfferingReconciliationItem.Decision.APPROVED,
                        CourseOfferingReconciliationItem.Decision.REJECTED):
        raise ValidationError('Decision must be APPROVED or REJECTED.')
    note = str(note or '').strip()
    if not note:
        raise ValidationError('An approval/rejection note is required for the audit trail.')
    item.decision = decision
    item.decision_by = actor
    item.decision_note = note
    item.decided_at = timezone.now()
    item.save(update_fields=['decision', 'decision_by', 'decision_note', 'decided_at'])
    return item


def preview_plan(plan):
    """Validate proposed master-data edits without writing anything."""
    item_rows = []
    blockers = []
    section_totals = defaultdict(lambda: {'section_id': None, 'section': None, 'active_periods_before': 0, 'proposed_deactivation_periods': 0})
    for item in plan.items.select_related('offering__section', 'offering__course').all():
        offering = item.offering
        current = _current_snapshot(offering)
        changed = current != item.before_snapshot
        scheduled_total = sum(s['periods'] for s in current['scheduled_periods_by_version'].values())
        if changed:
            blockers.append({'item_id': str(item.pk), 'code': 'SOURCE_CHANGED', 'detail': 'Offering or schedule-entry snapshot changed after proposal creation.'})
        if item.action == CourseOfferingReconciliationItem.Action.DEACTIVATE and scheduled_total:
            blockers.append({'item_id': str(item.pk), 'code': 'SCHEDULED_ENTRIES_EXIST', 'detail': f'{scheduled_total} periods across versions reference this offering; this workflow will not alter timetable entries.'})
        section = section_totals[offering.section_id]
        section.update(section_id=str(offering.section_id), section=offering.section.name)
        if offering.active and item.action == CourseOfferingReconciliationItem.Action.DEACTIVATE:
            section['proposed_deactivation_periods'] += offering.weekly_periods
        item_rows.append({
            'item_id': str(item.pk), 'offering': _identity(offering), 'action': item.action,
            'decision': item.decision, 'rationale': item.rationale, 'evidence': item.evidence,
            'scheduled_periods_by_version': current['scheduled_periods_by_version'],
            'scheduled_status_by_version': {
                version_id: ('OVER_SCHEDULED' if summary['periods'] > offering.weekly_periods
                             else 'UNDER_SCHEDULED' if summary['periods'] < offering.weekly_periods else 'MATCH')
                for version_id, summary in current['scheduled_periods_by_version'].items()
            },
            'before_active_periods': offering.weekly_periods if offering.active else 0,
            'after_active_periods': 0 if item.action == CourseOfferingReconciliationItem.Action.DEACTIVATE else offering.weekly_periods,
        })
    for section_id, values in section_totals.items():
        values['active_periods_before'] = CourseOffering.objects.filter(
            section_id=section_id, active=True
        ).aggregate(total=Sum('weekly_periods'))['total'] or 0
    return {
        'plan_id': str(plan.pk), 'plan_status': plan.status, 'read_only': True,
        'items': item_rows, 'section_period_totals': [
            {**values, 'proposed_active_periods': values['active_periods_before'] - values['proposed_deactivation_periods']}
            for values in section_totals.values()
        ],
        'blockers': blockers,
        'ready_to_apply': not blockers and bool(item_rows) and all(
            row['decision'] == CourseOfferingReconciliationItem.Decision.APPROVED for row in item_rows
        ),
        'timetable_entries_will_be_modified': False,
        'faculty_assignments_will_be_modified': False,
        'preflight_required_after_apply': True,
    }


@transaction.atomic
def apply_plan(*, plan_id, actor):
    if not is_academic_admin(actor):
        raise PermissionError('Only an academic administrator may apply approved changes.')
    plan = CourseOfferingReconciliationPlan.objects.select_for_update().get(pk=plan_id)
    if plan.status != CourseOfferingReconciliationPlan.Status.DRAFT:
        raise ValidationError('Only a draft proposal can be applied.')
    items = list(plan.items.select_for_update().select_related('offering__section', 'offering__course').all())
    if not items or any(item.decision != CourseOfferingReconciliationItem.Decision.APPROVED for item in items):
        raise ValidationError('Every offering change must have its own explicit administrator approval before apply.')
    preview = preview_plan(plan)
    if preview['blockers']:
        raise ValidationError({'blockers': preview['blockers']})
    for item in items:
        offering = CourseOffering.objects.select_for_update().get(pk=item.offering_id)
        if _current_snapshot(offering) != item.before_snapshot:
            raise ValidationError(f'Offering or schedule references for {offering.pk} changed while applying; no changes were committed.')
        if item.action == CourseOfferingReconciliationItem.Action.DEACTIVATE and ScheduleEntry.objects.filter(course_offering=offering).exists():
            raise ValidationError(f'Offering {offering.pk} still has timetable entries; refusing to deactivate it.')
        old = {'active': offering.active, 'weekly_periods': offering.weekly_periods}
        offering.active = False
        offering.save(update_fields=['active', 'updated_at'])
        item.evidence = {**item.evidence, 'applied_before': old, 'applied_after': {'active': False, 'weekly_periods': offering.weekly_periods}}
        item.save(update_fields=['evidence'])
        record_audit(
            'COURSE_OFFERING_RECONCILIATION_APPLIED', actor=actor,
            entity_type='CourseOffering', entity_id=offering.pk,
            old_data=old, new_data={'active': False, 'weekly_periods': offering.weekly_periods},
            metadata={'plan_id': str(plan.pk), 'item_id': str(item.pk), 'evidence': item.evidence},
        )
    plan.status = CourseOfferingReconciliationPlan.Status.APPLIED
    plan.applied_by = actor
    plan.applied_at = timezone.now()
    from scheduling.solver.service import preflight_generation
    from scheduling.models import TimetableVersion
    sections_by_semester = defaultdict(set)
    for item in items:
        sections_by_semester[str(item.offering.semester_id)].add(str(item.offering.section_id))
    preflight_results = {}
    for semester_id, affected_sections in sections_by_semester.items():
        drafts = TimetableVersion.objects.filter(
            timetable__semester_id=semester_id,
            status=TimetableVersion.Status.DRAFT,
        ).select_related('timetable').order_by('version_no')
        for version in drafts:
            check = preflight_generation(version, {'mode': 'FILL_GAPS', 'section_ids': sorted(affected_sections)})
            preflight_results[str(version.pk)] = {
                'version_no': version.version_no, 'valid': check.get('valid'),
                'errors': check.get('errors', []), 'warnings': check.get('warnings', []),
            }
    plan.post_apply_preflight = preflight_results
    plan.save(update_fields=['status', 'applied_by', 'applied_at', 'post_apply_preflight'])
    return plan


@transaction.atomic
def rollback_plan(*, plan_id, actor):
    if not is_academic_admin(actor):
        raise PermissionError('Only an academic administrator may roll back applied changes.')
    plan = CourseOfferingReconciliationPlan.objects.select_for_update().get(pk=plan_id)
    if plan.status != CourseOfferingReconciliationPlan.Status.APPLIED:
        raise ValidationError('Only an applied proposal can be rolled back.')
    items = list(plan.items.select_for_update().select_related('offering__section', 'offering__course').all())
    for item in items:
        offering = CourseOffering.objects.select_for_update().get(pk=item.offering_id)
        expected = item.evidence.get('applied_after', {})
        if offering.active != expected.get('active') or offering.weekly_periods != expected.get('weekly_periods'):
            raise ValidationError(f'Offering {offering.pk} changed after apply; refusing unsafe rollback.')
        current_schedule = _schedule_snapshot(offering)
        expected_schedule = {key: item.before_snapshot.get(key) for key in ('entry_ids', 'scheduled_periods_by_version')}
        if current_schedule != expected_schedule:
            raise ValidationError(f'Timetable references for offering {offering.pk} changed; refusing rollback.')
    for item in items:
        offering = CourseOffering.objects.select_for_update().get(pk=item.offering_id)
        offering.active = item.before_snapshot['active']
        offering.save(update_fields=['active', 'updated_at'])
        record_audit(
            'COURSE_OFFERING_RECONCILIATION_ROLLED_BACK', actor=actor,
            entity_type='CourseOffering', entity_id=offering.pk,
            old_data={'active': False}, new_data={'active': offering.active},
            metadata={'plan_id': str(plan.pk), 'item_id': str(item.pk)},
        )
    plan.status = CourseOfferingReconciliationPlan.Status.ROLLED_BACK
    plan.rolled_back_by = actor
    plan.rolled_back_at = timezone.now()
    plan.save(update_fields=['status', 'rolled_back_by', 'rolled_back_at'])
    return plan
