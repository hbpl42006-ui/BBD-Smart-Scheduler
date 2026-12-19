"""Version-isolated academic requirement proposals and their effective resolver."""
from django.core.exceptions import ValidationError
from django.db import IntegrityError, connection, transaction
from django.utils import timezone

from accounts.models import Role
from academics.models import (
    CourseOffering, TimetableRequirementApprovalEvent, TimetableRequirementChangeItem,
    TimetableRequirementChangePlan, TimetableSectionMappingReview,
)
from scheduling.models import TimetableVersion


ADMIN_ROLES = {Role.SUPER_ADMIN, Role.ACADEMIC_ADMIN}


def _admin(actor):
    return bool(actor and actor.is_authenticated and (actor.is_superuser or actor.role in ADMIN_ROLES))


def _version_fingerprint(version):
    from faculty.workload import version_schedule_fingerprint
    return version_schedule_fingerprint(version)


def _master_snapshot(offering):
    return {
        'offering_id': str(offering.pk), 'section_id': str(offering.section_id),
        'course_id': str(offering.course_id), 'weekly_periods': offering.weekly_periods,
        'activity_type': offering.default_class_type,
        'required_block_size': offering.required_block_size,
        'allow_remainder_period': offering.allow_remainder_period,
        'room_type_requirement': offering.room_type_requirement,
        'preferred_room_id': str(offering.preferred_room_id) if offering.preferred_room_id else None,
        'active': offering.active, 'updated_at': offering.updated_at.isoformat(),
    }


def _table_exists(model):
    return model._meta.db_table in connection.introspection.table_names()


def create_requirement_plan(*, version_id, title, items, actor):
    if not _admin(actor):
        raise PermissionError('Only an academic administrator may create version-scoped academic proposals.')
    if not str(title or '').strip() or not isinstance(items, list) or not items:
        raise ValidationError('A plan title and at least one proposal item are required.')
    try:
        version = TimetableVersion.objects.select_related('timetable').get(pk=version_id)
    except (TimetableVersion.DoesNotExist, ValueError, TypeError) as exc:
        raise ValidationError('Unknown timetable version.') from exc
    if version.status != TimetableVersion.Status.DRAFT:
        raise ValidationError('Academic requirement proposals can target DRAFT versions only.')
    version_fp = _version_fingerprint(version)
    with transaction.atomic():
        plan = TimetableRequirementChangePlan.objects.create(
            version=version, title=str(title).strip(), created_by=actor,
            version_fingerprint=version_fp,
        )
        for data in items:
            try:
                offering = CourseOffering.objects.select_for_update().select_related('section').get(pk=data['offering_id'])
            except (CourseOffering.DoesNotExist, KeyError, ValueError, TypeError) as exc:
                raise ValidationError(f"Unknown CourseOffering: {data.get('offering_id')}") from exc
            if offering.semester_id != version.timetable.semester_id or offering.section.semester_id != version.timetable.semester_id:
                raise ValidationError(f'Offering {offering.pk} is outside the target version semester.')
            kind = data.get('change_type')
            if kind not in TimetableRequirementChangeItem.ChangeType.values:
                raise ValidationError(f'Unsupported change_type: {kind}')
            rationale = str(data.get('justification') or '').strip()
            evidence = data.get('source_evidence')
            if not rationale or not isinstance(evidence, dict) or not evidence:
                raise ValidationError('Each item requires a justification and source_evidence object.')
            if not (evidence.get('workbook_sha256') or evidence.get('source_fingerprint') or
                    (evidence.get('workbook') and evidence.get('worksheet') and evidence.get('cell'))):
                raise ValidationError('Source evidence must identify a workbook fingerprint or exact workbook/worksheet/cell provenance.')
            proposed = data.get('proposed_weekly_periods')
            if kind == TimetableRequirementChangeItem.ChangeType.SET_WEEKLY_PERIODS:
                if isinstance(proposed, bool) or not isinstance(proposed, int) or proposed < 0:
                    raise ValidationError('proposed_weekly_periods must be a non-negative integer.')
                if proposed % max(1, offering.required_block_size) and not offering.allow_remainder_period:
                    raise ValidationError('Proposed periods conflict with the current practical block size; block changes require a separate approved proposal.')
            elif proposed is not None:
                raise ValidationError('Exclusion proposals cannot also set proposed_weekly_periods.')
            pending = TimetableRequirementChangeItem.objects.filter(
                version=version, offering=offering, status=TimetableRequirementChangeItem.Status.PENDING).exists()
            if pending:
                raise ValidationError(f'A pending proposal already exists for {offering.course.code} / {offering.section.name}.')
            TimetableRequirementChangeItem.objects.create(
                plan=plan, version=version, offering=offering, section=offering.section,
                change_type=kind, current_weekly_periods=offering.weekly_periods,
                proposed_weekly_periods=proposed, activity_type=offering.default_class_type,
                required_block_size=offering.required_block_size,
                source_evidence=evidence, justification=rationale,
                master_snapshot=_master_snapshot(offering), version_fingerprint=version_fp,
            )
            item = TimetableRequirementChangeItem.objects.get(plan=plan, offering=offering)
            TimetableRequirementApprovalEvent.objects.create(
                requirement_item=item, actor=actor, action='PROPOSED',
                note=rationale, before_state={}, after_state={'status': item.status,
                    'change_type': kind, 'proposed_weekly_periods': proposed},
            )
    return plan


def _item_stale(item, *, check_version=True):
    item.version.refresh_from_db()
    item.offering.refresh_from_db()
    reasons = []
    if check_version and _version_fingerprint(item.version) != item.version_fingerprint:
        reasons.append('Timetable allocations/reservations changed after proposal creation.')
    if _master_snapshot(item.offering) != item.master_snapshot:
        reasons.append('CourseOffering master data changed after proposal creation.')
    return reasons


@transaction.atomic
def decide_requirement_item(*, item_id, actor, action, note):
    if not _admin(actor):
        raise PermissionError('Only an academic administrator may review academic proposals.')
    item = TimetableRequirementChangeItem.objects.select_for_update().select_related('plan', 'version', 'offering').get(pk=item_id)
    if item.version.status != TimetableVersion.Status.DRAFT:
        raise ValidationError('Academic requirements can only be reviewed while the target version is DRAFT.')
    if item.plan.created_by_id == actor.pk:
        raise PermissionError('The proposal creator cannot review their own proposal.')
    if item.status not in {TimetableRequirementChangeItem.Status.PENDING,
                           TimetableRequirementChangeItem.Status.NEEDS_CLARIFICATION}:
        raise ValidationError('This proposal has already received a final decision.')
    note = str(note or '').strip()
    if not note:
        raise ValidationError('A reviewer note is required.')
    if action not in {'APPROVE', 'REJECT', 'NEEDS_CLARIFICATION'}:
        raise ValidationError('Action must be APPROVE, REJECT, or NEEDS_CLARIFICATION.')
    before = {'status': item.status, 'reviewer_id': str(item.reviewer_id) if item.reviewer_id else None}
    if action == 'APPROVE':
        stale = _item_stale(item)
        if stale:
            raise ValidationError({'stale': stale})
        from scheduling.models import ScheduleEntry
        scheduled = ScheduleEntry.objects.filter(version=item.version, course_offering=item.offering).exclude(
            entry_type=ScheduleEntry.EntryType.LIBRARY)
        scheduled_periods = sum(scheduled.values_list('block_length', flat=True))
        proposed_periods = (0 if item.change_type == TimetableRequirementChangeItem.ChangeType.EXCLUDE_FOR_VERSION
                            else item.proposed_weekly_periods)
        if scheduled_periods > proposed_periods:
            locked_periods = sum(scheduled.filter(locked=True).values_list('block_length', flat=True))
            raise ValidationError({'entry_impact': [
                f'Approval blocked: {scheduled_periods} existing v5 teaching periods exceed the proposed '
                f'{proposed_periods} periods ({locked_periods} locked). Review existing entries through a separate '
                'approved entry-resolution workflow before approving this requirement.'
            ]})
        conflict = TimetableRequirementChangeItem.objects.select_for_update().filter(
            version=item.version, offering=item.offering,
            status=TimetableRequirementChangeItem.Status.APPROVED).exclude(pk=item.pk).exists()
        if conflict:
            raise ValidationError('A conflicting approved effective requirement already exists for this version/offering.')
        new_status = TimetableRequirementChangeItem.Status.APPROVED
    elif action == 'REJECT':
        new_status = TimetableRequirementChangeItem.Status.REJECTED
    else:
        new_status = TimetableRequirementChangeItem.Status.NEEDS_CLARIFICATION
    item.status = new_status
    item.reviewer = actor
    item.review_note = note
    item.reviewed_at = timezone.now()
    try:
        with transaction.atomic():
            item.save(update_fields=['status', 'reviewer', 'review_note', 'reviewed_at', 'updated_at'])
    except IntegrityError as exc:
        raise ValidationError('A conflicting approved effective requirement already exists for this version/offering.') from exc
    TimetableRequirementApprovalEvent.objects.create(
        requirement_item=item, actor=actor, action=action, note=note,
        before_state=before, after_state={'status': new_status},
    )
    return item


def get_effective_requirements(version_id):
    """Return active master offerings with approved, non-stale version overrides."""
    version = TimetableVersion.objects.select_related('timetable').get(pk=version_id)
    offerings = list(CourseOffering.objects.filter(
        semester=version.timetable.semester, active=True).select_related('section', 'course'))
    overrides = {}
    stale = []
    if _table_exists(TimetableRequirementChangeItem):
        approved = TimetableRequirementChangeItem.objects.filter(
            version=version, status=TimetableRequirementChangeItem.Status.APPROVED
        ).select_related('offering', 'plan')
        for item in approved:
            overrides[str(item.offering_id)] = item
            reasons = _item_stale(item, check_version=False)
            if reasons:
                stale.append({'item_id': str(item.pk), 'course_offering_id': str(item.offering_id),
                              'reasons': reasons})
    result = []
    for offering in offerings:
        item = overrides.get(str(offering.pk))
        if item and any(row['item_id'] == str(item.pk) for row in stale):
            item = None
        excluded = bool(item and item.change_type == TimetableRequirementChangeItem.ChangeType.EXCLUDE_FOR_VERSION)
        periods = (item.proposed_weekly_periods if item and item.change_type == TimetableRequirementChangeItem.ChangeType.SET_WEEKLY_PERIODS
                   else offering.weekly_periods)
        result.append({
            'version_id': str(version.pk), 'course_offering_id': str(offering.pk),
            'section_id': str(offering.section_id), 'section': offering.section.name,
            'course_code': offering.course.code,
            'global_weekly_periods': offering.weekly_periods,
            'effective_weekly_periods': periods, 'activity_type': item.activity_type if item else offering.default_class_type,
            'required_block_size': item.required_block_size if item else offering.required_block_size, 'excluded': excluded,
            'provenance': ({'kind': 'APPROVED_VERSION_OVERRIDE', 'item_id': str(item.pk),
                            'evidence': item.source_evidence, 'reviewed_by': str(item.reviewer_id)}
                           if item else {'kind': 'GLOBAL_MASTER', 'offering_updated_at': offering.updated_at.isoformat()}),
        })
    return {'version_id': str(version.pk), 'requirements': result, 'stale_approved_items': stale}


def annotate_effective_requirements(version, offerings):
    payload = get_effective_requirements(version.pk)
    rows = {row['course_offering_id']: row for row in payload['requirements']}
    for offering in offerings:
        row = rows.get(str(offering.pk))
        offering.effective_weekly_periods = row['effective_weekly_periods'] if row else offering.weekly_periods
        offering.effective_activity_type = row['activity_type'] if row else offering.default_class_type
        offering.effective_required_block_size = row['required_block_size'] if row else offering.required_block_size
        offering.effective_excluded = row['excluded'] if row else False
        offering.effective_provenance = row['provenance'] if row else {'kind': 'GLOBAL_MASTER'}
    return payload


@transaction.atomic
def propose_section_mapping(*, version_id, worksheet, section_id, source_evidence, source_fingerprint, actor):
    if not _admin(actor):
        raise PermissionError('Only an academic administrator may propose source section mappings.')
    version = TimetableVersion.objects.select_related('timetable').get(pk=version_id)
    if version.status != TimetableVersion.Status.DRAFT:
        raise ValidationError('Mappings can only be proposed for a DRAFT version.')
    from academics.models import Section
    section = Section.objects.get(pk=section_id, semester=version.timetable.semester,
                                  program__department__institution=version.timetable.institution)
    fingerprint = str(source_fingerprint or '').strip().lower()
    if (not worksheet or not isinstance(source_evidence, dict) or not source_evidence or
            len(fingerprint) != 64 or any(char not in '0123456789abcdef' for char in fingerprint)):
        raise ValidationError('Worksheet, source evidence and workbook fingerprint are required.')
    if TimetableSectionMappingReview.objects.filter(version=version, worksheet=worksheet,
            status__in=[TimetableSectionMappingReview.Status.PENDING,
                        TimetableSectionMappingReview.Status.APPROVED]).exists():
        raise ValidationError('This worksheet already has a pending or approved mapping for the target version.')
    try:
        review = TimetableSectionMappingReview.objects.create(
            version=version, worksheet=worksheet, section=section,
            source_evidence=source_evidence, source_fingerprint=fingerprint,
            section_snapshot=_section_snapshot(section),
            created_by=actor)
    except IntegrityError as exc:
        raise ValidationError('A pending or approved mapping already exists for this worksheet/version.') from exc
    TimetableRequirementApprovalEvent.objects.create(
        mapping_review=review, actor=actor, action='PROPOSED',
        note=f'Proposed {worksheet} to {section.name}.', before_state={},
        after_state={'status': review.status, 'section_id': str(section.pk),
                     'source_fingerprint': source_fingerprint})
    return review


@transaction.atomic
def decide_section_mapping(*, review_id, actor, action, note, source_fingerprint):
    if not _admin(actor):
        raise PermissionError('Only an academic administrator may decide source mappings.')
    review = TimetableSectionMappingReview.objects.select_for_update().select_related('version').get(pk=review_id)
    if review.created_by_id == actor.pk:
        raise PermissionError('The mapping proposer cannot review their own mapping.')
    if review.status != TimetableSectionMappingReview.Status.PENDING:
        raise ValidationError('This mapping review is no longer pending.')
    if not note or not note.strip():
        raise ValidationError('A reviewer note is required.')
    if action == 'APPROVE' and (review.version.status != TimetableVersion.Status.DRAFT or
                                source_fingerprint != review.source_fingerprint):
        raise ValidationError('Mapping approval is stale: version or source workbook fingerprint changed.')
    if action == 'APPROVE':
        review.section.refresh_from_db()
        if _section_snapshot(review.section) != review.section_snapshot:
            raise ValidationError('Mapping approval is stale: candidate section identity changed after proposal.')
    mapping_actions = {'APPROVE': TimetableSectionMappingReview.Status.APPROVED,
                       'REJECT': TimetableSectionMappingReview.Status.REJECTED,
                       'NEEDS_CLARIFICATION': TimetableSectionMappingReview.Status.NEEDS_CLARIFICATION}
    if action not in mapping_actions:
        raise ValidationError('Unknown mapping review action.')
    before = {'status': review.status}
    review.status = mapping_actions[action]
    review.reviewer = actor
    review.review_note = note.strip()
    review.reviewed_at = timezone.now()
    review.save(update_fields=['status', 'reviewer', 'review_note', 'reviewed_at', 'updated_at'])
    TimetableRequirementApprovalEvent.objects.create(
        mapping_review=review, actor=actor, action=action, note=note.strip(),
        before_state=before, after_state={'status': review.status, 'section_id': str(review.section_id)})
    return review


def approved_section_mappings(version):
    if not _table_exists(TimetableSectionMappingReview):
        return {}
    return {row.worksheet: row.section for row in TimetableSectionMappingReview.objects.filter(
        version=version, status=TimetableSectionMappingReview.Status.APPROVED)}


def _section_snapshot(section):
    return {'section_id': str(section.pk), 'name': section.name,
            'program_id': str(section.program_id), 'year': section.year,
            'semester_id': str(section.semester_id)}


def stale_approved_section_mappings(version, source_fingerprint):
    if not _table_exists(TimetableSectionMappingReview):
        return []
    return list(TimetableSectionMappingReview.objects.filter(
        version=version, status=TimetableSectionMappingReview.Status.APPROVED
    ).exclude(source_fingerprint=source_fingerprint).values_list('worksheet', flat=True))
