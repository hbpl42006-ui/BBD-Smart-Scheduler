"""Apply only academics 0015-0017 to the verified LOCAL SQLite DB."""
import hashlib
import json
import os
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

from verify_academic_reconciliation_migrations import (
    BACKEND, EXPECTED_FINGERPRINT, OUT, PENDING, ROOT, SOURCE, TARGET, V5,
    digest, integrity, readonly, snapshot,
)

PRIOR = OUT / '20261014T200708485012Z_report.json'
MIGRATIONS = [BACKEND / 'academics' / 'migrations' / f'{name}.py' for name in PENDING]
TABLES = [
    'academics_timetablerequirementchangeplan',
    'academics_timetablerequirementchangeitem',
    'academics_timetablesectionmappingreview',
    'academics_timetablerequirementapprovalevent',
]


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    backup = OUT / f'{stamp}_pre_local_apply.sqlite3'
    report_file = OUT / f'{stamp}_local_apply_report.json'
    report = {'status': 'BLOCKED', 'target_database': str(SOURCE), 'backup': str(backup), 'checks': {}}
    migration_started = False
    output = []
    try:
        previous = json.loads(PRIOR.read_text(encoding='utf-8'))
        if previous['status'] != 'PASS' or Path(previous['source']).resolve() != SOURCE.resolve():
            raise RuntimeError('Prior isolated PASS report does not match target')
        if previous['checks']['forward_plan'] != [['academics', x] for x in PENDING]:
            raise RuntimeError('Prior tested migration plan differs')
        tested_at = PRIOR.stat().st_mtime_ns
        migration_info = []
        for path in MIGRATIONS:
            if not path.is_file() or path.stat().st_mtime_ns >= tested_at:
                raise RuntimeError(f'Migration file changed since isolated PASS: {path}')
            body = path.read_text(encoding='utf-8')
            if any(term in body for term in ('migrations.RunPython', 'migrations.RunSQL', "model_name='courseoffering'", 'AlterModelTable')):
                raise RuntimeError(f'Potential global CourseOffering operation: {path.name}')
            migration_info.append({'file': str(path), 'sha256': digest(path), 'modified_utc': datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).isoformat()})
        report['checks']['migration_files'] = migration_info
        if SOURCE.resolve() != (ROOT / 'backend' / 'db.sqlite3').resolve():
            raise RuntimeError('Local DB path differs from requested target')
        report['checks']['source_integrity_before'] = integrity(SOURCE)
        with readonly(SOURCE) as conn:
            report['checks']['source_foreign_key_check_before'] = conn.execute('PRAGMA foreign_key_check').fetchall()
        if report['checks']['source_integrity_before'] != 'ok' or report['checks']['source_foreign_key_check_before']:
            raise RuntimeError('Source database fails integrity or foreign-key check')
        before = snapshot(SOURCE)
        report['before'] = before
        if before['migration_rows'] or before['v5_entries']['count'] != 1478 or before['v5_faculty']['count'] != 1478 or before['course_offerings']['count'] != 628:
            raise RuntimeError('Source migration status or baseline record counts differ')
        for key in ('v5_entries', 'v5_faculty', 'v4_version_row', 'v4_entries', 'v4_faculty', 'course_offerings', 'lib_reservations'):
            if before[key] != previous['before'][key]:
                raise RuntimeError(f'Current baseline differs from isolated PASS baseline: {key}')
        sys.path.insert(0, str(BACKEND))
        os.environ['DJANGO_SETTINGS_MODULE'] = 'config.settings'
        from django.conf import settings
        # Override even a DATABASE_URL setting: no server, network, or alternate DB.
        settings.DATABASES['default'] = {'ENGINE': 'django.db.backends.sqlite3', 'NAME': str(SOURCE)}
        import django
        django.setup()
        from django.db import connection
        from django.db.migrations.executor import MigrationExecutor
        from django.core.management import call_command
        from scheduling.models import TimetableVersion
        from faculty.workload import version_schedule_fingerprint
        active = Path(connection.settings_dict['NAME']).resolve()
        report['checks']['active_django_database'] = str(active)
        if active != SOURCE.resolve() or connection.vendor != 'sqlite':
            raise RuntimeError('Active Django database is not intended local SQLite')
        fingerprint = version_schedule_fingerprint(TimetableVersion.objects.get(pk=V5))
        report['checks']['v5_fingerprint_before'] = fingerprint
        if fingerprint != EXPECTED_FINGERPRINT or fingerprint != previous['checks']['v5_fingerprint_before']:
            raise RuntimeError('v5 canonical fingerprint differs from isolated PASS')
        graph = MigrationExecutor(connection).migration_plan([TARGET])
        planned = [(node.app_label, node.name) for node, backwards in graph if not backwards]
        report['checks']['pending_graph'] = planned
        if planned != [('academics', name) for name in PENDING]:
            raise RuntimeError('Unexpected pending migration included')
        # Consistent online backup using SQLite backup API, never a live file copy.
        with readonly(SOURCE) as src, sqlite3.connect(backup) as dst:
            src.backup(dst)
        report['checks']['backup_integrity'] = integrity(backup)
        with readonly(backup) as conn:
            report['checks']['backup_foreign_key_check'] = conn.execute('PRAGMA foreign_key_check').fetchall()
        if report['checks']['backup_integrity'] != 'ok' or report['checks']['backup_foreign_key_check'] or snapshot(backup) != before:
            raise RuntimeError('Fresh backup integrity or baseline comparison failed')
        if version_schedule_fingerprint(TimetableVersion.objects.get(pk=V5)) != fingerprint or snapshot(SOURCE) != before:
            raise RuntimeError('Local database changed during preflight or backup')
        if Path(connection.settings_dict['NAME']).resolve() != SOURCE.resolve():
            raise RuntimeError('Active database path changed before migration')
        migration_started = True
        from io import StringIO
        stream = StringIO()
        call_command('migrate', TARGET[0], TARGET[1], interactive=False, verbosity=1, stdout=stream)
        output.append(stream.getvalue())
        report['migration_output'] = output
        stream = StringIO()
        call_command('showmigrations', 'academics', stdout=stream)
        report['showmigrations_academics'] = stream.getvalue()
        stream = StringIO()
        call_command('check', stdout=stream)
        report['django_check'] = stream.getvalue()
        report['checks']['remaining_plan'] = [(node.app_label, node.name) for node, backwards in MigrationExecutor(connection).migration_plan([TARGET])]
        if report['checks']['remaining_plan']:
            raise RuntimeError('Migrations remain pending')
        after = snapshot(SOURCE)
        report['after'] = after
        report['checks']['existing_data_unchanged'] = {key: before[key] == after[key] for key in before if key != 'migration_rows'}
        if not all(report['checks']['existing_data_unchanged'].values()):
            raise RuntimeError('Existing timetable or academic data changed')
        if after['migration_rows'] != [(name,) for name in PENDING]:
            raise RuntimeError('Unexpected migration ledger')
        report['checks']['v5_fingerprint_after'] = version_schedule_fingerprint(TimetableVersion.objects.get(pk=V5))
        if report['checks']['v5_fingerprint_after'] != fingerprint:
            raise RuntimeError('v5 canonical fingerprint changed')
        report['checks']['sqlite_integrity_after'] = integrity(SOURCE)
        with readonly(SOURCE) as conn:
            report['checks']['sqlite_foreign_key_check_after'] = conn.execute('PRAGMA foreign_key_check').fetchall()
            existing = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            report['checks']['reconciliation_tables'] = {table: table in existing for table in TABLES}
            report['checks']['new_table_counts'] = {table: conn.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0] for table in TABLES if table in existing}
        if report['checks']['sqlite_integrity_after'] != 'ok' or report['checks']['sqlite_foreign_key_check_after'] or not all(report['checks']['reconciliation_tables'].values()) or any(report['checks']['new_table_counts'].values()):
            raise RuntimeError('Post-migration integrity, table, or empty-state check failed')
        from django.urls import resolve
        api_paths = [
            '/api/academic-reconciliation/requirements/',
            '/api/versions/' + str(V5) + '/effective-requirements/',
        ]
        report['checks']['api_routes'] = {path: resolve(path).func.view_class.__name__ for path in api_paths}
        from academics.versioned_requirements import get_effective_requirements
        report['checks']['review_ui_schema_read'] = {'effective_requirements': len(get_effective_requirements(V5)['requirements']), 'plans': report['checks']['new_table_counts'][TABLES[0]]}
        report['status'] = 'PASS'
    except Exception as exc:
        report['error'] = f'{type(exc).__name__}: {exc}'
        report['migration_started'] = migration_started
    report_file.write_text(json.dumps(report, indent=2, default=str) + '\n', encoding='utf-8')
    print(json.dumps({'status': report['status'], 'report': str(report_file), 'error': report.get('error'), 'migration_output': report.get('migration_output')}))
    return 0 if report['status'] == 'PASS' else 1


if __name__ == '__main__':
    sys.exit(main())
