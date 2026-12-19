import json
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from scheduling.services.timetable_migration import migration_json_dumps
from scheduling.services.timetable_reconciliation import reconcile_timetable_package


class Command(BaseCommand):
    help = 'Read-only reconciliation of a timetable migration package against current master data.'

    def add_arguments(self, parser):
        parser.add_argument('--package', required=True)
        parser.add_argument('--mapping-file', help='Optional explicit source UUID to target UUID map.')
        parser.add_argument('--output', help='Write the complete JSON reconciliation report to this path.')

    def handle(self, *args, **options):
        try:
            payload = json.loads(Path(options['package']).expanduser().read_text(encoding='utf-8'))
            mapping = {}
            if options['mapping_file']:
                mapping = json.loads(Path(options['mapping_file']).expanduser().read_text(encoding='utf-8'))
            report = reconcile_timetable_package(payload, explicit_mapping=mapping)
            encoded = migration_json_dumps(report, indent=2, sort_keys=True)
            if options['output']:
                Path(options['output']).expanduser().write_text(encoded, encoding='utf-8')
            self.stdout.write(encoded)
        except Exception as exc:
            raise CommandError(str(exc)) from exc
