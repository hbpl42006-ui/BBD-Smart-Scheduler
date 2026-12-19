"""Read-only source audit and isolated SQLite migration safety check."""
import hashlib
import json
import os
import sqlite3
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / 'backend'
SOURCE = BACKEND / 'db.sqlite3'
OUT = ROOT / 'artifacts' / 'migration_safety'
V5 = uuid.UUID('b97544f8-ff6c-4082-871b-9c8ac09a3c67')
EXPECTED_FINGERPRINT = '4302609f93e3b4d510d8aa0b33cc338e418412be455de8c19ffb5862dc3068e1'
TARGET = ('academics', '0017_section_mapping_identity_snapshot')
PENDING = [
    '0015_versioned_academic_requirement_reviews',
    '0016_section_mapping_review_retries',
    '0017_section_mapping_identity_snapshot',
]


def digest(path):
    sha = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            sha.update(block)
    return sha.hexdigest()


def readonly(path):
    conn = sqlite3.connect(path.as_uri() + '?mode=ro', uri=True)
    conn.execute('PRAGMA query_only=ON')
    return conn


def integrity(path):
    with readonly(path) as conn:
        return conn.execute('PRAGMA integrity_check').fetchone()[0]


def table_digest(conn, table, where='', params=()):
    assert table.replace('_', '').isalnum()
    rows = conn.execute(f'SELECT * FROM "{table}" {where} ORDER BY id', params).fetchall()
    encoded = json.dumps(rows, default=lambda x: {'blob_hex': x.hex()} if isinstance(x, bytes) else TypeError(type(x).__name__), separators=(',', ':'))
    return {'count': len(rows), 'sha256': hashlib.sha256(encoded.encode()).hexdigest()}


def snapshot(path):
    with readonly(path) as conn:
        v5 = conn.execute('SELECT id,timetable_id,version_no,status FROM scheduling_timetableversion WHERE id=?', (V5.hex,)).fetchone()
        if not v5 or v5[2:] != (5, 'DRAFT'):
            raise RuntimeError('Target v5 DRAFT is absent or has the wrong status')
        v4 = conn.execute('SELECT id,status FROM scheduling_timetableversion WHERE timetable_id=? AND version_no=4', (v5[1],)).fetchone()
        if not v4 or v4[1] != 'PUBLISHED':
            raise RuntimeError('Published v4 is absent')
        result = {'v5': str(V5), 'v5_status': v5[3], 'v4': str(uuid.UUID(hex=v4[0])), 'v4_status': v4[1]}
        for label, vid in [('v5', v5[0]), ('v4', v4[0])]:
            result[label + '_version_row'] = table_digest(conn, 'scheduling_timetableversion', 'WHERE id=?', (vid,))
            result[label + '_entries'] = table_digest(conn, 'scheduling_scheduleentry', 'WHERE version_id=?', (vid,))
            result[label + '_faculty'] = table_digest(conn, 'scheduling_scheduleentryfaculty',
                'WHERE schedule_entry_id IN (SELECT id FROM scheduling_scheduleentry WHERE version_id=?)', (vid,))
        result['course_offerings'] = table_digest(conn, 'academics_courseoffering')
        result['lib_reservations'] = table_digest(conn, 'scheduling_timetablesourcereservation')
        result['migration_rows'] = sorted(conn.execute("SELECT name FROM django_migrations WHERE app='academics' AND name GLOB '001[567]*'").fetchall())
        return result


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    backup = OUT / f'{stamp}_backup.sqlite3'
    test_db = OUT / f'{stamp}_isolated.sqlite3'
    report_path = OUT / f'{stamp}_report.json'
    report = {'status': 'BLOCKED', 'source': str(SOURCE), 'backup': str(backup),
              'isolated_database': str(test_db), 'target_version': str(V5), 'checks': {}}
    try:
        if not SOURCE.is_file() or SOURCE.resolve() in (backup.resolve(), test_db.resolve()):
            raise RuntimeError('Source path missing or overlaps destination')
        source_hash = digest(SOURCE)
        report['checks']['source_integrity'] = integrity(SOURCE)
        if report['checks']['source_integrity'] != 'ok':
            raise RuntimeError('Source integrity_check failed')
        with readonly(SOURCE) as src, sqlite3.connect(backup) as dst:
            src.backup(dst)
        report['checks']['backup_integrity'] = integrity(backup)
        with readonly(backup) as src, sqlite3.connect(test_db) as dst:
            src.backup(dst)
        report['checks']['isolated_integrity_before'] = integrity(test_db)
        if report['checks']['backup_integrity'] != 'ok' or report['checks']['isolated_integrity_before'] != 'ok':
            raise RuntimeError('Backup/test integrity_check failed')
        before = snapshot(test_db)
        report['before'] = before
        if before['v5_entries']['count'] != 1478 or before['v5_faculty']['count'] != 1478:
            raise RuntimeError('v5 counts differ from expected 1478/1478')
        if before['migration_rows']:
            raise RuntimeError('Some target migrations already exist in backup')
        sys.path.insert(0, str(BACKEND))
        os.environ['DJANGO_SETTINGS_MODULE'] = 'config.settings'
        from django.conf import settings
        settings.DATABASES['default'] = {'ENGINE': 'django.db.backends.sqlite3', 'NAME': str(test_db)}
        import django
        django.setup()
        from django.core.management import call_command
        from django.db import connection, transaction
        from django.db.migrations.executor import MigrationExecutor
        from scheduling.models import TimetableVersion
        from faculty.workload import version_schedule_fingerprint
        actual = Path(connection.settings_dict['NAME']).resolve()
        report['checks']['active_database_before_migration'] = str(actual)
        if actual != test_db.resolve() or actual == SOURCE.resolve() or actual == backup.resolve():
            raise RuntimeError('Unsafe active Django database path')
        version = TimetableVersion.objects.get(pk=V5)
        fingerprint = version_schedule_fingerprint(version)
        report['checks']['v5_fingerprint_before'] = fingerprint
        if fingerprint != EXPECTED_FINGERPRINT:
            raise RuntimeError('v5 fingerprint differs from known baseline')
        plan = MigrationExecutor(connection).migration_plan([TARGET])
        forward = [(node.app_label, node.name) for node, backwards in plan if not backwards]
        report['checks']['forward_plan'] = forward
        if forward != [('academics', name) for name in PENDING]:
            raise RuntimeError('Unexpected pending migration graph')
        call_command('migrate', TARGET[0], TARGET[1], interactive=False, verbosity=0)
        call_command('check', verbosity=0)
        report['checks']['django_system_check'] = 'PASS'
        report['checks']['migration_plan_after'] = [(node.app_label, node.name) for node, backwards in MigrationExecutor(connection).migration_plan([TARGET])]
        if report['checks']['migration_plan_after']:
            raise RuntimeError('Target migration is not fully applied on isolated database')
        from academics.versioned_requirements import get_effective_requirements, create_requirement_plan, decide_requirement_item
        from academics.models import CourseOffering, TimetableRequirementChangeItem
        from accounts.models import User, Role
        from django.core.exceptions import ValidationError
        from rest_framework.test import APIClient
        from django.test.utils import override_settings
        from faculty.workload import version_schedule_fingerprint
        v4 = TimetableVersion.objects.get(pk=uuid.UUID(before['v4']))
        base_v5 = {r['course_offering_id']: r for r in get_effective_requirements(V5)['requirements']}
        base_v4 = {r['course_offering_id']: r for r in get_effective_requirements(v4.pk)['requirements']}
        candidate = CourseOffering.objects.filter(semester=version.timetable.semester, active=True,
            weekly_periods__gte=2, required_block_size=1).order_by('id').first()
        if not candidate or str(candidate.pk) not in base_v5:
            raise RuntimeError('No suitable offering for isolated resolver test')
        oid = str(candidate.pk)
        report['checks']['resolver_candidate'] = oid
        with transaction.atomic():
            creator = User.objects.create_user(f'safety-creator-{stamp}@test.invalid', 'unused', role=Role.ACADEMIC_ADMIN)
            reviewer = User.objects.create_user(f'safety-reviewer-{stamp}@test.invalid', 'unused', role=Role.SUPER_ADMIN)
            editor = User.objects.create_user(f'safety-editor-{stamp}@test.invalid', 'unused', role=Role.TIMETABLE_COORDINATOR)
            def proposal():
                return create_requirement_plan(version_id=V5, title='ISOLATED SAFETY TEST', actor=creator,
                    items=[{'offering_id': oid, 'change_type': TimetableRequirementChangeItem.ChangeType.SET_WEEKLY_PERIODS,
                    'proposed_weekly_periods': candidate.weekly_periods - 1,
                    'justification': 'Isolated migration safety test only.',
                    'source_evidence': {'workbook_sha256': 'a' * 64, 'worksheet': 'SAFETY TEST', 'cell': 'A1'}}]).items.get()
            item = proposal()
            api = APIClient()
            endpoint = f'/api/academic-reconciliation/requirements/{item.plan_id}/items/{item.pk}/approve/'
            with override_settings(ALLOWED_HOSTS=['testserver']):
                api.force_authenticate(user=editor)
                editor_status = api.post(endpoint, {'note': 'unauthorized'}, format='json').status_code
                api.force_authenticate(user=creator)
                creator_status = api.post(endpoint, {'note': 'self approval'}, format='json').status_code
            if editor_status != 403 or creator_status != 403:
                raise RuntimeError(f'API permission failure: editor={editor_status}, creator={creator_status}')
            report['checks']['api_approval_permissions'] = {'non_admin': editor_status, 'self_approval': creator_status}
            assert get_effective_requirements(V5)['requirements']
            def current(vid):
                return next(r for r in get_effective_requirements(vid)['requirements'] if r['course_offering_id'] == oid)['effective_weekly_periods']
            if current(V5) != candidate.weekly_periods:
                raise RuntimeError('Pending proposal affected effective requirements')
            try:
                decide_requirement_item(item_id=item.pk, actor=editor, action='APPROVE', note='unauthorized')
                raise RuntimeError('Non-admin approval was accepted')
            except PermissionError:
                pass
            try:
                decide_requirement_item(item_id=item.pk, actor=creator, action='APPROVE', note='self approval')
                raise RuntimeError('Self approval was accepted')
            except PermissionError:
                pass
            CourseOffering.objects.filter(pk=candidate.pk).update(weekly_periods=candidate.weekly_periods + 1)
            try:
                decide_requirement_item(item_id=item.pk, actor=reviewer, action='APPROVE', note='stale approval')
                raise RuntimeError('Stale approval was accepted')
            except ValidationError:
                pass
            CourseOffering.objects.filter(pk=candidate.pk).update(weekly_periods=candidate.weekly_periods)
            decide_requirement_item(item_id=item.pk, actor=reviewer, action='REJECT', note='safety test rejection')
            if current(V5) != candidate.weekly_periods:
                raise RuntimeError('Rejected proposal affected requirements')
            item2 = proposal()
            decide_requirement_item(item_id=item2.pk, actor=reviewer, action='APPROVE', note='isolated test approval')
            if current(V5) != candidate.weekly_periods - 1 or current(v4.pk) != base_v4[oid]['effective_weekly_periods']:
                raise RuntimeError('Approval is not correctly scoped to v5')
            report['checks']['resolver_permissions_stale_rejected_approved'] = 'PASS (isolated transaction rolled back)'
            transaction.set_rollback(True)
        if {r['course_offering_id']: r['effective_weekly_periods'] for r in get_effective_requirements(V5)['requirements']} != {k: r['effective_weekly_periods'] for k, r in base_v5.items()}:
            raise RuntimeError('Isolated behavior test was not rolled back')
        after = snapshot(test_db)
        report['after'] = after
        stable = [k for k in before if k != 'migration_rows']
        report['checks']['unchanged_existing_records'] = {k: before[k] == after[k] for k in stable}
        if not all(report['checks']['unchanged_existing_records'].values()):
            raise RuntimeError('Existing records changed during isolated migrations')
        report['checks']['v5_fingerprint_after'] = version_schedule_fingerprint(TimetableVersion.objects.get(pk=V5))
        if report['checks']['v5_fingerprint_after'] != fingerprint:
            raise RuntimeError('v5 canonical fingerprint changed')
        if sorted(after['migration_rows']) != [(name,) for name in PENDING]:
            raise RuntimeError('Migration ledger does not contain exactly the pending migrations')
        with readonly(test_db) as conn:
            report['checks']['foreign_key_check'] = conn.execute('PRAGMA foreign_key_check').fetchall()
            report['checks']['new_tables'] = sorted(row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name LIKE 'academics_timetablerequirement%' OR type='table' AND name='academics_timetablesectionmappingreview'").fetchall())
        if report['checks']['foreign_key_check']:
            raise RuntimeError('Dangling foreign keys in migrated test database')
        report['checks']['isolated_integrity_after'] = integrity(test_db)
        if report['checks']['isolated_integrity_after'] != 'ok':
            raise RuntimeError('Migrated isolated database integrity_check failed')
        report['checks']['source_unchanged_sha256'] = digest(SOURCE) == source_hash
        report['checks']['source_migrations_unchanged'] = snapshot(SOURCE)['migration_rows'] == before['migration_rows']
        if not all([report['checks']['source_unchanged_sha256'], report['checks']['source_migrations_unchanged']]):
            raise RuntimeError('Source database changed during test')
        report['status'] = 'PASS'
    except Exception as exc:
        report['error'] = f'{type(exc).__name__}: {exc}'
    report_path.write_text(json.dumps(report, indent=2, default=str) + '\n', encoding='utf-8')
    print(json.dumps({'status': report['status'], 'report': str(report_path), 'error': report.get('error')}))
    return 0 if report['status'] == 'PASS' else 1


if __name__ == '__main__':
    sys.exit(main())
