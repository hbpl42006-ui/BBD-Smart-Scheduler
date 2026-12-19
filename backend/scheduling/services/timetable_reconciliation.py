"""Read-only reconciliation of a timetable migration package against this DB."""
from collections import defaultdict
from copy import copy

from django.apps import apps
from academics.models import CourseOffering
from academics.weekly_off import get_section_weekly_off_policy
from common.models import TimeSlot
from faculty.models import Faculty, FacultyAvailability
from rooms.models import RoomAvailability
from rooms.services.eligibility import room_eligibility_error
from scheduling.models import ScheduleEntry, ScheduleEntryFaculty, TimetableVersion
from scheduling.weekdays import WEEKDAY_NAMES, WORKING_DAYS
from scheduling.services.timetable_migration import (
    _model_snapshot, _model_snapshot_cached, _normalized_identity, _production_v5_fingerprint,
    _legacy_snapshot, _verify_package, canonical_json_value, migration_json_dumps,
)

IGNORED_IDENTITY_FIELDS = {'id', 'created_at', 'updated_at', 'password', 'last_login'}


def _model_for(label):
    model = apps.get_model(label)
    if model is None:
        raise LookupError(f'Unsupported referenced model {label}.')
    return model


def _entry_issue(code, message, entry, severity='BLOCKER', **extra):
    return {
        'code': code, 'severity': severity, 'message': message,
        'version_id': entry.get('_version_id'), 'entry_id': entry.get('id'),
        'section_id': entry.get('section_id'), 'course_offering_id': entry.get('course_offering_id'),
        'room_id': entry.get('room_id'), **extra,
    }


def reconcile_timetable_package(payload, explicit_mapping=None):
    """Compare references and planned allocations with current DB state; never writes."""
    _model_snapshot_cached.cache_clear()
    _verify_package(payload)
    explicit_mapping = explicit_mapping or {}
    selected_version_ids = {row['id'] for row in payload['versions']}
    blockers = []
    grouped_differences = []
    safe_mappings = []
    targets = {}
    source_refs = {}
    references = defaultdict(dict)
    reverse_mappings = defaultdict(dict)

    for version in payload['versions']:
        for label, records in version.get('references', {}).items():
            for source_id, ref in records.items():
                previous = references[label].get(source_id)
                if previous and _normalized_identity(previous.get('identity')) != _normalized_identity(ref.get('identity')):
                    blockers.append({
                        'code': 'PACKAGE_REFERENCE_SNAPSHOT_CONFLICT', 'severity': 'BLOCKER',
                        'model': label, 'object_uuid': source_id,
                        'message': 'The same source UUID has inconsistent identity snapshots across versions.',
                    })
                references[label][source_id] = ref

    mapped_ids = defaultdict(dict)
    for label, records in references.items():
        model = _model_for(label)
        for source_id, ref in records.items():
            target_id = explicit_mapping.get(label, {}).get(source_id, source_id)
            try:
                target = model.objects.get(pk=target_id)
            except (model.DoesNotExist, ValueError, TypeError):
                blockers.append({
                    'code': 'MISSING_TARGET_REFERENCE', 'severity': 'BLOCKER',
                    'model': label, 'object_uuid': source_id, 'destination_uuid': target_id,
                    'source_value': ref.get('identity'),
                    'message': 'No target master-data record exists for this UUID/mapping.',
                })
                continue
            source_identity = ref.get('identity') or {}
            destination_identity = _model_snapshot(target)
            direct = []
            relationships = []
            for field in model._meta.concrete_fields:
                name = field.name
                if name in IGNORED_IDENTITY_FIELDS:
                    continue
                source_value = source_identity.get(name)
                destination_value = destination_identity.get(name)
                if field.is_relation and (field.many_to_one or field.one_to_one):
                    source_fk = source_value.get('id') if isinstance(source_value, dict) else None
                    destination_fk = str(getattr(target, field.attname)) if getattr(target, field.attname) else None
                    relation_label = field.remote_field.model._meta.label
                    mapped_source_fk = explicit_mapping.get(relation_label, {}).get(source_fk, source_fk)
                    if str(mapped_source_fk) != str(destination_fk):
                        relationships.append({
                            'field': name, 'source_uuid': source_fk,
                            'destination_uuid': destination_fk,
                            'expected_mapped_uuid': mapped_source_fk,
                            'relation_model': relation_label,
                        })
                elif canonical_json_value(source_value) != canonical_json_value(destination_value):
                    direct.append({
                        'field': name, 'source': source_value,
                        'destination': destination_value,
                    })
            key = (label, source_id)
            mapped_ids[label][source_id] = str(target.pk)
            prior_source = reverse_mappings[label].get(str(target.pk))
            if prior_source is not None and prior_source != source_id:
                blockers.append({
                    'code': 'AMBIGUOUS_MASTER_MAPPING', 'severity': 'BLOCKER',
                    'model': label, 'destination_uuid': str(target.pk),
                    'source_uuids': sorted({prior_source, source_id}),
                    'message': 'Multiple source UUIDs map to one destination UUID.',
                })
            reverse_mappings[label][str(target.pk)] = source_id
            targets[key] = target
            source_refs[key] = ref
            # A related record with a different UUID requires an explicit mapping,
            # even if its natural identity happens to be equivalent.
            if str(target.pk) != str(source_id) and source_id not in explicit_mapping.get(label, {}):
                relationships.append({
                    'field': 'id', 'source_uuid': source_id,
                    'destination_uuid': str(target.pk),
                    'expected_mapped_uuid': source_id,
                    'relation_model': label,
                })
            if direct or relationships:
                severity = 'BLOCKER'
                group = {
                    'model': label, 'object_uuid': source_id,
                    'destination_uuid': str(target.pk), 'severity': severity,
                    'direct_configuration_differences': direct,
                    'relationship_mapping_differences': relationships,
                    'timetable_impact': 'Requires allocation checks below; exact identity import is blocked until reconciled.',
                }
                grouped_differences.append(group)
                blockers.append({
                    'code': 'MASTER_DATA_IDENTITY_DIFFERENCE', 'severity': severity,
                    'model': label, 'object_uuid': source_id,
                    'destination_uuid': str(target.pk),
                    'direct_configuration_differences': direct,
                    'relationship_mapping_differences': relationships,
                    'message': 'Master-data identity differs; no automatic source/destination value is selected.',
                })
            else:
                safe_mappings.append({
                    'model': label, 'source_uuid': source_id,
                    'destination_uuid': str(target.pk), 'identity_match': True,
                })

    # Add parent rows where only a referenced dependency differs, then explain
    # differences inherited from linked dependencies without duplicating
    # those dependency's own field-level findings in the parent object's report.
    for source_id, ref in references.get('academics.CourseOffering', {}).items():
        identity = ref.get('identity') or {}
        inherited_groups = []
        for field_name in ('preferred_room', 'course', 'section', 'semester'):
            link = identity.get(field_name)
            if not isinstance(link, dict) or not link.get('id'):
                continue
            model_field = CourseOffering._meta.get_field(field_name)
            dep_group = next((item for item in grouped_differences
                              if item['model'] == model_field.remote_field.model._meta.label
                              and item['object_uuid'] == link['id']), None)
            if dep_group:
                inherited_groups.append(dep_group)
        if inherited_groups and not any(
            item['model'] == 'academics.CourseOffering' and item['object_uuid'] == source_id
            for item in grouped_differences
        ):
            grouped_differences.append({
                'model': 'academics.CourseOffering', 'object_uuid': source_id,
                'destination_uuid': mapped_ids.get('academics.CourseOffering', {}).get(source_id),
                'severity': 'BLOCKER', 'direct_configuration_differences': [],
                'relationship_mapping_differences': [],
                'timetable_impact': 'Inherited dependency differences are reported separately.',
            })
    for group in grouped_differences:
        parent_model = _model_for(group['model'])
        ref = source_refs.get((group['model'], group['object_uuid']), {})
        nested = ref.get('identity') or {}
        inherited = []
        for model_field in parent_model._meta.concrete_fields:
            if not model_field.is_relation or not (model_field.many_to_one or model_field.one_to_one):
                continue
            field_name = model_field.name
            link = nested.get(field_name)
            if not isinstance(link, dict) or not link.get('id'):
                continue
            dep_group = next((item for item in grouped_differences
                              if item['model'] == model_field.remote_field.model._meta.label
                              and item['object_uuid'] == link['id']), None)
            if dep_group:
                inherited.append({
                    'field': field_name, 'related_model': dep_group['model'],
                    'related_uuid': link['id'],
                    'difference_fields': sorted({
                        row['field'] for row in dep_group['direct_configuration_differences']
                    }),
                })
        group['inherited_dependency_differences'] = inherited
        if group['model'] == 'academics.CourseOffering':
            group['direct_course_offering_configuration_only'] = bool(
                group['direct_configuration_differences'])

    allocation_issues = []
    allocation_summaries = []
    room_uses = defaultdict(list)
    for version in payload['versions']:
        version_id = version['id']
        entries = [{**item, '_version_id': version_id} for item in version['entries']]
        issue_count_before = len(allocation_issues)
        windows = {}
        indexed = defaultdict(list)
        occupied = defaultdict(set)
        for entry in entries:
            section_id = mapped_ids.get('academics.Section', {}).get(entry['section_id'])
            offering_id = mapped_ids.get('academics.CourseOffering', {}).get(entry['course_offering_id'])
            slot_id = mapped_ids.get('common.TimeSlot', {}).get(entry['start_slot_id'])
            room_id = mapped_ids.get('rooms.Room', {}).get(entry.get('room_id')) if entry.get('room_id') else None
            section = targets.get(('academics.Section', entry['section_id']))
            offering = targets.get(('academics.CourseOffering', entry['course_offering_id']))
            start = targets.get(('common.TimeSlot', entry['start_slot_id']))
            room = targets.get(('rooms.Room', entry['room_id'])) if entry.get('room_id') else None
            if not all((section_id, offering_id, slot_id, section, offering, start)):
                allocation_issues.append(_entry_issue(
                    'ALLOCATION_DEPENDENCY_UNRESOLVED',
                    'At least one section, offering, or time-slot reference could not be resolved.', entry))
                continue
            slots = list(TimeSlot.objects.filter(
                template_id=start.template_id, order__gte=start.order).order_by('order')[:entry['block_length']])
            windows[entry['id']] = slots
            slot_ids = [str(slot.pk) for slot in slots]
            if entry['weekday'] not in WORKING_DAYS:
                allocation_issues.append(_entry_issue(
                    'WEEKEND_SCHEDULING_NOT_ALLOWED', 'Production scheduling policy permits Monday-Friday only.',
                    entry, weekday=entry['weekday']))
            weekly_off = get_section_weekly_off_policy(section, semester=section.semester)
            if (weekly_off and weekly_off.policy_type == 'WEEKLY_OFF'
                    and entry['weekday'] == weekly_off.weekday):
                allocation_issues.append(_entry_issue(
                    'SECTION_WEEKLY_OFF_DAY_VIOLATION',
                    f'Section is configured OFF on {WEEKDAY_NAMES[entry["weekday"]]}.',
                    entry, weekday=entry['weekday']))
            if len(slots) != entry['block_length']:
                allocation_issues.append(_entry_issue('INVALID_SLOT_BLOCK', 'Block extends beyond available canonical slots.', entry))
            if any(slot.is_break for slot in slots):
                allocation_issues.append(_entry_issue('BREAK_OVERLAP', 'Block crosses a canonical break.', entry))
            if offering.section_id != section.pk or offering.semester_id != section.semester_id:
                allocation_issues.append(_entry_issue(
                    'OFFERING_SECTION_MISMATCH', 'Production offering is not assigned to the mapped section and semester.',
                    entry, target_offering_section_id=str(offering.section_id), target_section_id=str(section.pk)))
            if not offering.active:
                allocation_issues.append(_entry_issue('OFFERING_INACTIVE', 'Mapped production CourseOffering is inactive.', entry))

            if entry['delivery_mode'] == 'ONLINE' and room:
                allocation_issues.append(_entry_issue('ONLINE_ROOM_ASSIGNED', 'Online allocation has a physical room.', entry))
            elif entry['delivery_mode'] == 'OFFLINE' and room is None:
                allocation_issues.append(_entry_issue('OFFLINE_ROOM_MISSING', 'Offline allocation has no resolved production Room.', entry))
            elif entry['delivery_mode'] == 'OFFLINE' and room:
                blocked = {
                    (str(item.room_id), item.weekday, str(item.time_slot_id))
                    for item in RoomAvailability.objects.filter(
                        room_id=room.pk, status__in=['BLOCKED', 'MAINTENANCE'])
                }
                policy_errors = []
                error = room_eligibility_error(
                    room, offering, section, activity_type=entry['entry_type'],
                    weekday=entry['weekday'], slot_ids=slot_ids, blocked_slots=blocked)
                if error:
                    policy_errors.append((error, 'canonical_production_policy'))
                # The canonical validator returns its first hard failure. Also
                # probe later policy dimensions on an in-memory copy with the
                # earlier dimensions made eligible, without touching database data.
                relaxed = copy(room)
                relaxed.active = True
                relaxed.capacity = max(room.capacity, section.student_strength)
                relaxed.allowed_year = None
                relaxed.reserved_program_id = section.program_id
                relaxed.reserved_year = section.year
                relaxed.exclusive_reservation = True
                downstream_error = room_eligibility_error(
                    relaxed, offering, section, activity_type=entry['entry_type'],
                    weekday=entry['weekday'], slot_ids=slot_ids, blocked_slots=blocked)
                if downstream_error and all(
                    item[0]['code'] != downstream_error['code'] for item in policy_errors
                ):
                    policy_errors.append((downstream_error, 'after_other_policy_dimensions_are_satisfied'))
                for error, check_scope in policy_errors:
                    allocation_issues.append(_entry_issue(
                        error['code'], error['message'], entry,
                        policy_check=check_scope,
                        target_room_code=room.code, target_room_type=room.room_type,
                        target_capacity=room.capacity, section_strength=section.student_strength,
                        required_room_type=offering.room_type_requirement,
                        exclusive_reservation=room.exclusive_reservation,
                    ))
                room_uses[entry.get('room_id')].append({
                    'version_id': version_id, 'entry_id': entry['id'],
                    'section': section.name, 'section_strength': section.student_strength,
                    'weekday': entry['weekday'], 'slots': slot_ids,
                    'production_capacity': room.capacity, 'production_room_type': room.room_type,
                })

            faculty_ids = []
            for assignment in entry.get('assignments', []):
                faculty_source_id = assignment['faculty_id']
                faculty = targets.get(('faculty.Faculty', faculty_source_id))
                if not faculty:
                    allocation_issues.append(_entry_issue(
                        'FACULTY_REFERENCE_UNRESOLVED', 'Faculty assignment does not resolve to production Faculty.',
                        entry, faculty_id=faculty_source_id))
                    continue
                faculty_ids.append(str(faculty.pk))
                if not faculty.active:
                    allocation_issues.append(_entry_issue(
                        'FACULTY_INACTIVE', 'Assigned production Faculty record is inactive.', entry,
                        faculty_id=faculty_source_id, faculty_name=faculty.name))
                for slot in slots:
                    availability = FacultyAvailability.objects.filter(
                        faculty_id=faculty.pk, weekday=entry['weekday'], time_slot=slot).first()
                    if availability and not availability.is_available:
                        allocation_issues.append(_entry_issue(
                            'FACULTY_UNAVAILABLE', 'Assigned production Faculty is unavailable in this period.',
                            entry, faculty_id=faculty_source_id, slot_id=str(slot.pk)))
            for slot in slots:
                slot_key = str(slot.pk)
                indexed[('section', str(section.pk), entry['weekday'], slot_key)].append(entry)
                if room:
                    indexed[('room', str(room.pk), entry['weekday'], slot_key)].append(entry)
                for faculty_id in faculty_ids:
                    indexed[('faculty', faculty_id, entry['weekday'], slot_key)].append(entry)

        for (resource_type, resource_id, weekday, slot_id), collisions in indexed.items():
            distinct_entries = {item['id']: item for item in collisions}
            if len(distinct_entries) < 2:
                continue
            allocation_issues.append({
                'code': f'{resource_type.upper()}_CLASH', 'severity': 'BLOCKER',
                'message': f'{resource_type.title()} is allocated to multiple entries in an overlapping period.',
                'version_id': version_id, 'resource_id': resource_id,
                'weekday': weekday, 'slot_id': slot_id,
                'entry_ids': sorted(distinct_entries),
            })
        allocation_summaries.append({
            'version_id': version_id, 'entries': len(entries),
            'faculty_assignments': sum(len(item.get('assignments', [])) for item in entries),
            'allocation_blocker_count': len(allocation_issues) - issue_count_before,
        })

    # Compare source v5 semantics with the explicitly mapped target v5. This is
    # evidence only; the report never approves a non-equivalent lineage.
    lineage = []
    for version in payload['versions']:
        predecessor = version.get('external_predecessor')
        if not predecessor or predecessor.get('id') in selected_version_ids:
            continue
        source_parent = predecessor['id']
        target_parent = explicit_mapping.get('scheduling.TimetableVersion', {}).get(source_parent, source_parent)
        try:
            target_fp, target_version = _production_v5_fingerprint(target_parent)
        except Exception as exc:
            lineage.append({
                'source_version_id': source_parent, 'target_version_id': target_parent,
                'status': 'UNRESOLVED', 'error': str(exc), 'severity': 'BLOCKER',
            })
            continue
        source_fp = predecessor.get('semantic_fingerprint') or {}
        equivalent = (source_fp.get('count') == target_fp['count']
                      and source_fp.get('sha256') == target_fp['sha256'])
        expected_timetable_id = explicit_mapping.get(
            'scheduling.Timetable', {}).get(version['timetable_id'], version['timetable_id'])
        timetable_matches = str(target_version.timetable_id) == str(expected_timetable_id)
        row = {
            'source_version_id': source_parent, 'target_version_id': str(target_version.pk),
            'source_count': source_fp.get('count'), 'source_sha256': source_fp.get('sha256'),
            'target_count': target_fp['count'], 'target_sha256': target_fp['sha256'],
            'academically_equivalent': equivalent,
            'target_timetable_matches': timetable_matches,
            'status': ('EQUIVALENT' if equivalent and timetable_matches
                       else 'NON_EQUIVALENT_APPROVAL_REQUIRED' if not equivalent
                       else 'TARGET_TIMETABLE_MISMATCH'),
            'severity': 'INFO' if equivalent and timetable_matches else 'BLOCKER',
        }
        lineage.append(row)
        if not equivalent or not timetable_matches:
            blockers.append({
                'code': 'V5_LINEAGE_NON_EQUIVALENT', 'severity': 'BLOCKER',
                'message': ('Production v5 is not academically equivalent to the source predecessor; approval is not inferred.'
                            if not equivalent else 'Mapped predecessor is outside the target timetable.'),
                **row,
            })

    for source_room_id, uses in room_uses.items():
        group = next((item for item in grouped_differences
                      if item['model'] == 'rooms.Room' and item['object_uuid'] == source_room_id), None)
        if not group:
            continue
        fields = {item['field']: item for item in group['direct_configuration_differences']}
        capacity_diff = fields.get('capacity')
        if capacity_diff:
            dest_capacity = capacity_diff['destination']
            affected = [use for use in uses if use['section_strength'] > dest_capacity]
            capacity_diff['timetable_impact'] = {
                'affected_entry_count': len(affected), 'affected_allocations': affected,
                'severity': 'BLOCKER' if affected else 'IDENTITY_ONLY',
            }
        type_diff = fields.get('room_type')
        if type_diff:
            affected = [issue for issue in allocation_issues
                        if issue.get('room_id') == source_room_id and issue['code'] == 'ROOM_TYPE_MISMATCH']
            type_diff['timetable_impact'] = {
                'affected_entry_count': len(affected),
                'affected_entry_ids': [issue.get('entry_id') for issue in affected],
                'severity': 'BLOCKER' if affected else 'IDENTITY_ONLY',
            }
        reservation_fields = {'exclusive_reservation', 'reserved_program', 'reserved_year', 'allowed_year'}
        if reservation_fields.intersection(fields):
            affected = [issue for issue in allocation_issues
                        if issue.get('room_id') == source_room_id and issue['code'] in {
                            'ROOM_PROGRAM_YEAR_RESTRICTION', 'ROOM_YEAR_RESTRICTION',
                            'ROOM_ELIGIBILITY_EXCEPTION_DENIED', 'MTECH_RESERVED_ROOM_UNAVAILABLE'}]
            for name in reservation_fields.intersection(fields):
                fields[name]['timetable_impact'] = {
                    'affected_entry_count': len(affected),
                    'affected_entry_ids': [issue.get('entry_id') for issue in affected],
                    'severity': 'BLOCKER' if affected else 'IDENTITY_ONLY',
                }

    # Version/entry/assignment UUID conflicts and timetable/version-number
    # conflicts are checked read-only, mirroring the importer's fail-closed rules.
    version_conflicts = []
    already_identical_versions = []
    entry_id_owner = {}
    assignment_id_owner = {}
    for version in payload['versions']:
        version_id = version['id']
        target_timetable_id = explicit_mapping.get(
            'scheduling.Timetable', {}).get(version['timetable_id'], version['timetable_id'])
        existing = TimetableVersion.objects.filter(pk=version_id).first()
        version_no_owner = TimetableVersion.objects.filter(
            timetable_id=target_timetable_id, version_no=version['version_no']).first()
        if existing:
            expected_previous = version.get('previous_version_id')
            if expected_previous and expected_previous not in selected_version_ids:
                expected_previous = explicit_mapping.get(
                    'scheduling.TimetableVersion', {}).get(expected_previous, expected_previous)
            expected_creator = explicit_mapping.get(
                'accounts.User', {}).get(version.get('created_by_id'), version.get('created_by_id'))
            same_header = (
                str(existing.timetable_id) == str(target_timetable_id)
                and existing.version_no == version['version_no']
                and existing.status == TimetableVersion.Status.DRAFT
                and str(existing.previous_version_id) == str(expected_previous)
                and str(existing.created_by_id) == str(expected_creator)
                and existing.notes == version.get('notes', '')
                and existing.submitted_by_id is None and existing.submitted_at is None
                and existing.approved_by_id is None and existing.approved_at is None
                and existing.rejected_by_id is None and existing.rejected_at is None
                and not existing.rejection_reason
                and existing.published_by_id is None and existing.published_at is None
            )
            actual_entry_ids = {str(value) for value in existing.entries.values_list('id', flat=True)}
            expected_entry_ids = {item['id'] for item in version['entries']}
            same_rows = same_header and actual_entry_ids == expected_entry_ids
            if same_rows:
                for entry in version['entries']:
                    actual = ScheduleEntry.objects.filter(pk=entry['id'], version=existing).first()
                    expected_fields = {
                        'section_id': explicit_mapping.get('academics.Section', {}).get(entry['section_id'], entry['section_id']),
                        'course_offering_id': explicit_mapping.get('academics.CourseOffering', {}).get(entry['course_offering_id'], entry['course_offering_id']),
                        'start_slot_id': explicit_mapping.get('common.TimeSlot', {}).get(entry['start_slot_id'], entry['start_slot_id']),
                        'room_id': explicit_mapping.get('rooms.Room', {}).get(entry.get('room_id'), entry.get('room_id')),
                    }
                    if (not actual or any(
                        str(getattr(actual, name)) != str(value) if value is not None else getattr(actual, name) is not None
                        for name, value in expected_fields.items()
                    ) or any(getattr(actual, name) != entry[name] for name in (
                        'weekday', 'block_length', 'entry_type', 'delivery_mode', 'locked', 'note'))):
                        same_rows = False
                        break
                    expected_assignments = {
                        (item['id'], str(explicit_mapping.get('faculty.Faculty', {}).get(
                            item['faculty_id'], item['faculty_id'])), item['role'])
                        for item in entry.get('assignments', [])
                    }
                    actual_assignments = {
                        (str(a), str(b), role) for a, b, role in
                        actual.faculty_assignments.values_list('id', 'faculty_id', 'role')
                    }
                    if expected_assignments != actual_assignments:
                        same_rows = False
                        break
            if same_rows:
                already_identical_versions.append({
                    'version_id': version_id, 'status': existing.status,
                    'entry_count': len(expected_entry_ids), 'idempotent': True,
                })
            else:
                version_conflicts.append({
                    'code': 'VERSION_UUID_ALREADY_EXISTS', 'severity': 'BLOCKER',
                    'version_id': version_id, 'existing_status': existing.status,
                    'message': 'Existing version does not exactly match this package; overwrite is refused.',
                })
        if version_no_owner and str(version_no_owner.pk) != version_id:
            version_conflicts.append({
                'code': 'VERSION_NUMBER_CONFLICT', 'severity': 'BLOCKER',
                'version_id': version_id, 'version_no': version['version_no'],
                'existing_version_id': str(version_no_owner.pk),
                'message': 'The target timetable already uses this version number.',
            })
        predecessor_id = version.get('previous_version_id')
        if predecessor_id and predecessor_id not in selected_version_ids:
            predecessor = version.get('external_predecessor') or {}
            target_predecessor_id = explicit_mapping.get(
                'scheduling.TimetableVersion', {}).get(predecessor_id, predecessor_id)
            parent = TimetableVersion.objects.filter(pk=target_predecessor_id).select_related('timetable').first()
            if parent and str(parent.timetable_id) != str(target_timetable_id):
                version_conflicts.append({
                    'code': 'LINEAGE_TIMETABLE_MISMATCH', 'severity': 'BLOCKER',
                    'version_id': version_id, 'predecessor_id': predecessor_id,
                    'target_predecessor_id': str(parent.pk),
                    'expected_timetable_id': str(target_timetable_id),
                    'actual_timetable_id': str(parent.timetable_id),
                    'message': 'Mapped predecessor is not in the target timetable.',
                })
        for entry in version['entries']:
            owner = entry_id_owner.setdefault(entry['id'], version_id)
            if owner != version_id:
                version_conflicts.append({
                    'code': 'DUPLICATE_ENTRY_UUID_IN_PACKAGE', 'severity': 'BLOCKER',
                    'entry_id': entry['id'], 'version_ids': [owner, version_id],
                })
            existing_entry = ScheduleEntry.objects.filter(pk=entry['id']).first()
            if existing_entry and str(existing_entry.version_id) != version_id:
                version_conflicts.append({
                    'code': 'ENTRY_UUID_CONFLICT', 'severity': 'BLOCKER',
                    'entry_id': entry['id'], 'existing_version_id': str(existing_entry.version_id),
                })
            for assignment in entry.get('assignments', []):
                owner_entry = assignment_id_owner.setdefault(assignment['id'], entry['id'])
                if owner_entry != entry['id']:
                    version_conflicts.append({
                        'code': 'DUPLICATE_ASSIGNMENT_UUID_IN_PACKAGE', 'severity': 'BLOCKER',
                        'assignment_id': assignment['id'], 'entry_ids': [owner_entry, entry['id']],
                    })
                existing_assignment = ScheduleEntryFaculty.objects.filter(pk=assignment['id']).first()
                if existing_assignment and str(existing_assignment.schedule_entry_id) != entry['id']:
                    version_conflicts.append({
                        'code': 'ASSIGNMENT_UUID_CONFLICT', 'severity': 'BLOCKER',
                        'assignment_id': assignment['id'],
                        'existing_entry_id': str(existing_assignment.schedule_entry_id),
                    })
    blockers.extend(version_conflicts)

    remediation = []
    for group in grouped_differences:
        model = group['model']
        fields = {item['field'] for item in group['direct_configuration_differences']}
        if model == 'rooms.Room':
            if fields.intersection({'capacity', 'room_type', 'exclusive_reservation', 'reserved_program', 'reserved_year', 'allowed_year'}):
                remediation.append({
                    'object': f"{model} {group['object_uuid']}",
                    'required_decision': 'Confirm authoritative room register/policy; do not copy values automatically.',
                    'safe_next_action': 'If production values are authoritative, reallocate only affected draft entries to eligible rooms and rerun clash checks. If source values are authoritative, request a separately approved master-data correction and assess all timetable versions first.',
                    'approval_required': True,
                })
        elif model == 'academics.CourseOffering':
            remediation.append({
                'object': f"{model} {group['object_uuid']}",
                'required_decision': 'Review direct offering fields separately from preferred-room/section/course/semester dependencies.',
                'safe_next_action': 'Keep production offering unchanged unless the academic owner approves a master-data correction; otherwise alter only the draft allocation to satisfy production constraints.',
                'approval_required': True,
            })
        elif model == 'faculty.Faculty':
            remediation.append({
                'object': f"{model} {group['object_uuid']}",
                'required_decision': 'Verify faculty person identity and linked production account with an authorized HR/academic owner.',
                'safe_next_action': 'Do not swap User links by name; use an explicit Faculty UUID mapping only after identity is confirmed.',
                'approval_required': True,
            })
        else:
            remediation.append({
                'object': f"{model} {group['object_uuid']}",
                'required_decision': 'Review exact master-data difference with its owner.',
                'safe_next_action': 'No automatic data correction or identity bypass is proposed.',
                'approval_required': True,
            })
    for row in lineage:
        if row['status'] != 'EQUIVALENT':
            remediation.append({
                'object': f"scheduling.TimetableVersion {row['source_version_id']}",
                'required_decision': 'Obtain informed academic approval for a non-equivalent lineage mapping or choose a separate timetable branch.',
                'safe_next_action': 'Keep production v1-v5 and their master data unchanged; do not pass lineage approval flags until documented approval exists.',
                'approval_required': True,
            })

    for code in sorted({issue['code'] for issue in allocation_issues}):
        affected = [issue for issue in allocation_issues if issue['code'] == code]
        if code == 'SECTION_WEEKLY_OFF_DAY_VIOLATION':
            action = 'Move only the affected draft entries off the official OFF day; do not alter the policy without academic approval.'
        elif code.endswith('_CLASH'):
            action = 'Review the colliding draft allocations and move the minimum number of entries, preserving room and faculty constraints.'
        elif code.startswith('FACULTY_'):
            action = 'Confirm the production faculty identity and availability, then obtain approval for any draft reassignment.'
        elif code.startswith('ROOM_') or code in {'OFFLINE_ROOM_MISSING', 'ONLINE_ROOM_ASSIGNED'}:
            action = 'Keep production room policies unchanged; reallocate affected draft entries to production-eligible rooms or resolve delivery mode through academic review.'
        elif code == 'OFFERING_SECTION_MISMATCH':
            action = 'Confirm the official offering/section relationship; do not alter the master offering to force the migration.'
        else:
            action = 'Correct the affected draft allocation only after checking the authoritative academic source.'
        remediation.append({
            'issue_code': code, 'affected_count': len(affected),
            'entry_ids': sorted({issue.get('entry_id') for issue in affected if issue.get('entry_id')}),
            'required_decision': 'Academic owner review required.',
            'safe_next_action': action, 'approval_required': True,
        })
    unique_blockers = len(blockers) + len(allocation_issues)
    blockers.extend(allocation_issues)
    report = {
        'format': 'bbd-timetable-master-data-reconciliation',
        'format_version': 1,
        'read_only': True,
        'package_sha256': payload.get('sha256'),
        'versions': [
            {'id': row['id'], 'version_no': row['version_no'],
             'entry_count': len(row['entries']),
             'faculty_assignment_count': sum(len(item.get('assignments', [])) for item in row['entries'])}
            for row in payload['versions']
        ],
        'reference_counts': {label: len(records) for label, records in references.items()},
        'production_v1_v5_snapshot_sha256': _legacy_snapshot(),
        'safe_mappings': safe_mappings,
        'independent_master_data_differences': grouped_differences,
        'allocation_validation': allocation_summaries,
        'allocation_issues': allocation_issues,
        'version_conflicts': version_conflicts,
        'already_identical_versions': already_identical_versions,
        'v5_lineage': lineage,
        'blockers': blockers,
        'remediation_plan': remediation,
        'import_ready': unique_blockers == 0 and not allocation_issues,
        'master_data_writes_proposed': False,
        'production_v1_v5_mutations_proposed': False,
        'lineage_approval_granted': False,
        'migration_strategy': {
            'mode': 'DRAFT_ONLY',
            'production_master_data_changes': False,
            'production_v1_v5_changes': False,
            'publish_automatically': False,
            'non_equivalent_v5_lineage': 'BLOCKED pending informed academic approval; an isolated timetable fork would require a separately reviewed workflow.',
        },
    }
    return report
