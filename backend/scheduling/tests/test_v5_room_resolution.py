import json

import pytest
from django.core.management import call_command

from academics.models import CourseOffering, Section
from rooms.models import Room
from scheduling.management.commands import plan_v5_room_conflicts as planner
from scheduling.models import ScheduleEntry
from scheduling.services.validation import validate_version
from scheduling.test_scheduling import data as scheduler_data

pytestmark = pytest.mark.django_db


def _make_v5(data):
    version = data['version']
    version.version_no = 5
    version.status = 'DRAFT'
    version.save(update_fields=['version_no', 'status'])
    return version


def test_room_override_validation_is_global_and_does_not_persist(scheduler_data):
    version = _make_v5(scheduler_data)
    offering = scheduler_data['offering']
    offering.room_type_requirement = 'COMPUTER_LAB'
    offering.save(update_fields=['room_type_requirement'])
    entry = ScheduleEntry.objects.create(
        version=version, section=scheduler_data['section'], course_offering=offering,
        weekday=0, start_slot=scheduler_data['slots'][0], room=scheduler_data['room'],
    )
    computer_room = Room.objects.create(
        code='COMP-601', building='Main', floor='6', capacity=50, room_type='COMPUTER_LAB',
    )

    current = validate_version(version)
    proposed = validate_version(version, room_overrides={str(entry.pk): str(computer_room.pk)})

    assert any(item['type'] == 'ROOM_TYPE_MISMATCH' and item['entry_id'] == str(entry.pk)
               for item in current['conflicts'])
    assert not any(item.get('entry_id') == str(entry.pk) and item['type'] in {
        'ROOM_TYPE_MISMATCH', 'ROOM_CAPACITY_EXCEEDED', 'ROOM_INACTIVE', 'ROOM_CLASH',
    } for item in proposed['conflicts'])
    entry.refresh_from_db()
    assert entry.room_id == scheduler_data['room'].pk


def test_v5_room_planner_finds_global_alternative_without_writing(scheduler_data, tmp_path, monkeypatch):
    version = _make_v5(scheduler_data)
    monkeypatch.setattr(planner, 'TARGET_V5_ID', str(version.pk))
    offering = scheduler_data['offering']
    offering.room_type_requirement = 'COMPUTER_LAB'
    offering.save(update_fields=['room_type_requirement'])
    entry = ScheduleEntry.objects.create(
        version=version, section=scheduler_data['section'], course_offering=offering,
        weekday=0, start_slot=scheduler_data['slots'][0], room=scheduler_data['room'],
    )
    alternative = Room.objects.create(
        code='COMP-602', building='Main', floor='6', capacity=50, room_type='COMPUTER_LAB',
    )
    output = tmp_path / 'room-plan.json'

    call_command('plan_v5_room_conflicts', output=str(output), stdout=None)

    report = json.loads(output.read_text(encoding='utf-8'))
    entry.refresh_from_db()
    assert report['global_room_optimization']['solution_found'] is True
    assert report['global_room_optimization']['changed_entry_count'] == 1
    assert report['global_room_optimization']['room_conflict_total_after'] == 0
    assert report['room_audit']['entries'][0]['proposed_room']['id'] == str(alternative.pk)
    assert report['target']['entries'] == 1 and report['target']['entries_modified'] is False
    assert entry.room_id == scheduler_data['room'].pk


def test_v5_room_planner_reports_empty_domain_and_keeps_draft_unchanged(scheduler_data, tmp_path, monkeypatch):
    version = _make_v5(scheduler_data)
    monkeypatch.setattr(planner, 'TARGET_V5_ID', str(version.pk))
    offering = scheduler_data['offering']
    offering.room_type_requirement = 'COMPUTER_LAB'
    offering.save(update_fields=['room_type_requirement'])
    entry = ScheduleEntry.objects.create(
        version=version, section=scheduler_data['section'], course_offering=offering,
        weekday=0, start_slot=scheduler_data['slots'][0], room=scheduler_data['room'],
    )

    call_command('plan_v5_room_conflicts', output=str(tmp_path / 'no-room.json'), stdout=None)

    report = json.loads((tmp_path / 'no-room.json').read_text(encoding='utf-8'))
    entry.refresh_from_db()
    assert report['global_room_optimization']['solution_found'] is False
    assert report['global_room_optimization']['unresolved_entry_ids'] == [str(entry.pk)]
    assert report['room_audit']['entries'][0]['candidate_rejections']['ROOM_TYPE_MISMATCH'] >= 1
    assert entry.room_id == scheduler_data['room'].pk


def test_v5_room_planner_reports_global_collision_between_forced_rooms(scheduler_data, tmp_path, monkeypatch):
    version = _make_v5(scheduler_data)
    monkeypatch.setattr(planner, 'TARGET_V5_ID', str(version.pk))
    special_type = 'SUSTAINABLE_CHEMICAL_SCIENCES_LAB'
    only_lab = Room.objects.create(
        code='SPECIAL-110', building='Main', floor='1', capacity=50, room_type=special_type,
    )
    other_section = Section.objects.create(
        program=scheduler_data['program'], semester=scheduler_data['semester'],
        year=1, name='B', student_strength=40,
    )
    offering_a = scheduler_data['offering']
    offering_a.room_type_requirement = special_type
    offering_a.save(update_fields=['room_type_requirement'])
    offering_b = CourseOffering.objects.create(
        semester=scheduler_data['semester'], section=other_section,
        course=scheduler_data['course'], weekly_periods=1,
        room_type_requirement=special_type,
    )
    first = ScheduleEntry.objects.create(
        version=version, section=scheduler_data['section'], course_offering=offering_a,
        weekday=0, start_slot=scheduler_data['slots'][0], room=scheduler_data['room'],
    )
    second = ScheduleEntry.objects.create(
        version=version, section=other_section, course_offering=offering_b,
        weekday=0, start_slot=scheduler_data['slots'][0], room=scheduler_data['room'],
    )

    call_command('plan_v5_room_conflicts', output=str(tmp_path / 'collision.json'), stdout=None)

    report = json.loads((tmp_path / 'collision.json').read_text(encoding='utf-8'))
    assert report['global_room_optimization']['status'] == 'OPTIMAL'
    assert report['global_room_optimization']['complete_solution'] is False
    assert len(report['global_room_optimization']['unresolved_entry_ids']) == 1
    assert report['global_room_optimization']['room_conflict_total_after'] == 1
    first.refresh_from_db(); second.refresh_from_db()
    assert first.room_id == scheduler_data['room'].pk
    assert second.room_id == scheduler_data['room'].pk
    assert only_lab.pk not in {first.room_id, second.room_id}
