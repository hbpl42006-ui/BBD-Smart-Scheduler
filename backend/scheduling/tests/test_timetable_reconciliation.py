from uuid import uuid4

import pytest

from accounts.models import User, Role
from scheduling.models import ScheduleEntry, ScheduleEntryFaculty, TimetableVersion
from scheduling.services.timetable_migration import export_package
from scheduling.services.timetable_reconciliation import reconcile_timetable_package
from scheduling.test_scheduling import data


def _package_for_data(data):
    v5 = TimetableVersion.objects.create(
        timetable=data['timetable'], version_no=5, status='DRAFT', created_by=data['admin'])
    v6 = TimetableVersion.objects.create(
        timetable=data['timetable'], version_no=6, status='DRAFT', previous_version=v5,
        created_by=data['admin'])
    v7 = TimetableVersion.objects.create(
        timetable=data['timetable'], version_no=7, status='DRAFT', previous_version=v6,
        created_by=data['admin'])
    for version in (v6, v7):
        entry = ScheduleEntry.objects.create(
            version=version, section=data['section'], course_offering=data['offering'],
            weekday=0, start_slot=data['slots'][0], room=data['room'])
        ScheduleEntryFaculty.objects.create(
            schedule_entry=entry, faculty=data['faculty'], role='PRIMARY')
    return v5, v6, v7


def _diff(report, model, object_id):
    return next(row for row in report['independent_master_data_differences']
                if row['model'] == model and row['object_uuid'] == str(object_id))


@pytest.mark.django_db
def test_read_only_reconciliation_identical_dependencies_and_allocations_pass(data):
    _, v6, v7 = _package_for_data(data)
    package = export_package([str(v6.pk), str(v7.pk)])
    before = list(TimetableVersion.objects.values_list('id', 'version_no', 'status'))

    report = reconcile_timetable_package(package)

    assert report['read_only'] is True
    assert report['versions'][0]['entry_count'] == report['versions'][1]['entry_count'] == 1
    assert report['versions'][0]['faculty_assignment_count'] == 1
    assert report['independent_master_data_differences'] == []
    assert report['allocation_issues'] == []
    assert report['import_ready'] is True
    assert list(TimetableVersion.objects.values_list('id', 'version_no', 'status')) == before


@pytest.mark.django_db
def test_room_capacity_difference_reports_only_room_and_impacted_allocations(data):
    _, v6, v7 = _package_for_data(data)
    package = export_package([str(v6.pk), str(v7.pk)])
    data['room'].capacity = 30
    data['room'].save(update_fields=['capacity'])

    report = reconcile_timetable_package(package)

    room_diff = _diff(report, 'rooms.Room', data['room'].pk)
    capacity = next(row for row in room_diff['direct_configuration_differences']
                    if row['field'] == 'capacity')
    assert capacity['source'] == 50 and capacity['destination'] == 30
    assert capacity['timetable_impact']['affected_entry_count'] == 2
    assert {issue['code'] for issue in report['allocation_issues']} == {'ROOM_CAPACITY_EXCEEDED'}
    assert not any(
        row['model'] == 'academics.CourseOffering'
        and any(item['field'] == 'preferred_room'
                for item in row.get('direct_configuration_differences', []))
        for row in report['independent_master_data_differences'])


@pytest.mark.django_db
def test_room_type_and_reservation_differences_are_impact_checked(data):
    data['offering'].room_type_requirement = 'CLASSROOM'
    data['offering'].save(update_fields=['room_type_requirement'])
    _, v6, v7 = _package_for_data(data)
    package = export_package([str(v6.pk), str(v7.pk)])
    data['room'].room_type = 'COMPUTER_LAB'
    data['room'].exclusive_reservation = True
    data['room'].save(update_fields=['room_type', 'exclusive_reservation'])

    report = reconcile_timetable_package(package)

    room_diff = _diff(report, 'rooms.Room', data['room'].pk)
    fields = {row['field'] for row in room_diff['direct_configuration_differences']}
    assert {'room_type', 'exclusive_reservation'} <= fields
    issue_codes = {issue['code'] for issue in report['allocation_issues']}
    assert 'ROOM_TYPE_MISMATCH' in issue_codes
    assert 'ROOM_PROGRAM_YEAR_RESTRICTION' in issue_codes


@pytest.mark.django_db
def test_course_offering_direct_requirement_difference_is_separate_from_room(data):
    _, v6, v7 = _package_for_data(data)
    package = export_package([str(v6.pk), str(v7.pk)])
    data['offering'].room_type_requirement = 'COMPUTER_LAB'
    data['offering'].save(update_fields=['room_type_requirement'])

    report = reconcile_timetable_package(package)

    offering_diff = _diff(report, 'academics.CourseOffering', data['offering'].pk)
    assert offering_diff['direct_course_offering_configuration_only'] is True
    assert any(row['field'] == 'room_type_requirement'
               for row in offering_diff['direct_configuration_differences'])
    assert 'ROOM_TYPE_MISMATCH' in {issue['code'] for issue in report['allocation_issues']}


@pytest.mark.django_db
def test_preferred_room_difference_is_reported_as_inherited_not_offering_config(data):
    data['offering'].preferred_room = data['room']
    data['offering'].save(update_fields=['preferred_room'])
    _, v6, v7 = _package_for_data(data)
    package = export_package([str(v6.pk), str(v7.pk)])
    data['room'].capacity = 30
    data['room'].save(update_fields=['capacity'])

    report = reconcile_timetable_package(package)

    offering_diff = _diff(report, 'academics.CourseOffering', data['offering'].pk)
    assert offering_diff['direct_course_offering_configuration_only'] is False
    assert any(row['field'] == 'preferred_room' and row['related_model'] == 'rooms.Room'
               for row in offering_diff['inherited_dependency_differences'])
    assert any(row['model'] == 'rooms.Room' and row['object_uuid'] == str(data['room'].pk)
               for row in report['independent_master_data_differences'])


@pytest.mark.django_db
def test_faculty_linked_user_difference_and_missing_mapping_are_blockers(data):
    _, v6, v7 = _package_for_data(data)
    package = export_package([str(v6.pk), str(v7.pk)])
    replacement_user = User.objects.create_user(
        f'replacement-{uuid4()}@test.local', 'Pass12345!', role=Role.FACULTY,
        first_name='Different', last_name='Person')
    data['faculty'].user = replacement_user
    data['faculty'].save(update_fields=['user'])

    linked_report = reconcile_timetable_package(package)
    faculty_diff = _diff(linked_report, 'faculty.Faculty', data['faculty'].pk)
    assert any(row['field'] == 'user'
               for row in faculty_diff['relationship_mapping_differences'])
    assert linked_report['import_ready'] is False

    missing_report = reconcile_timetable_package(package, explicit_mapping={
        'rooms.Room': {str(data['room'].pk): str(uuid4())},
    })
    assert any(row['code'] == 'MISSING_TARGET_REFERENCE'
               and row['model'] == 'rooms.Room' for row in missing_report['blockers'])


@pytest.mark.django_db
def test_non_equivalent_v5_lineage_is_reported_without_approval(data):
    v5, v6, v7 = _package_for_data(data)
    package = export_package([str(v6.pk), str(v7.pk)])
    ScheduleEntry.objects.create(
        version=v5, section=data['section'], course_offering=data['offering'],
        weekday=1, start_slot=data['slots'][1], room=data['room'])

    report = reconcile_timetable_package(package)

    assert report['lineage_approval_granted'] is False
    assert any(row['code'] == 'V5_LINEAGE_NON_EQUIVALENT'
               for row in report['blockers'])
    assert report['import_ready'] is False
