from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from academics.models import CourseOffering
from common.course_offering_import import parse, replace_semester
from common.imports import rows_from_upload
from faculty.models import CourseOfferingFaculty
from scheduling.services.sheet_sync import backup_database, SheetSyncError


class Opened:
    """Lets the upload reader treat a path like an uploaded file."""

    def __init__(self, path):
        self.name, self._path = path, path

    def read(self):
        with open(self._path, 'rb') as handle:
            return handle.read()


def snapshot():
    """{(section, course, type): sorted employee codes} of every stored offering."""
    result = {}
    for offering in CourseOffering.objects.select_related('section', 'course'):
        codes = sorted(str(link.faculty.employee_code or link.faculty.name) for link in
                       CourseOfferingFaculty.objects.filter(course_offering=offering).select_related('faculty'))
        result[(offering.section.name, offering.course.code, offering.default_class_type)] = codes
    return result


class Command(BaseCommand):
    help = ('Replace the Course Offerings of the file\'s session and semester. Faculty is matched by Employee Code only. '
            'Dry run by default; --commit takes a database backup first and then writes.')

    def add_arguments(self, parser):
        parser.add_argument('file')
        parser.add_argument('--commit', action='store_true')

    def handle(self, *args, **options):
        result, prepared = parse(rows_from_upload(Opened(options['file'])))
        if result['invalid']:
            for error in result['errors'][:40]:
                self.stderr.write(f"row {error['row']}: {error['message']}")
            raise CommandError(f"{result['invalid']} invalid rows. Nothing was changed.")
        before = snapshot()
        backup = ''
        if options['commit']:
            try:
                backup = backup_database('course_offering_import')
            except SheetSyncError as error:
                raise CommandError(str(error)) from error
        with transaction.atomic():
            counts = replace_semester(prepared)
            after = snapshot()
            if not options['commit']:
                transaction.set_rollback(True)
        changed = [key for key in after if key in before and before[key] != after[key]]
        self.stdout.write(f"Mode: {'COMMIT' if options['commit'] else 'DRY RUN (rolled back)'}   backup: {backup or 'not taken'}")
        self.stdout.write(f"File rows: {result['total']}   offering groups: {len(prepared)}   rows without faculty: {result['warnings']}")
        self.stdout.write(f"Created {counts['offerings_created']}, updated {counts['offerings_updated']}, deleted {counts['offerings_deleted']}, "
                          f"kept because in use: {len(counts['offerings_kept_in_use'])} {counts['offerings_kept_in_use'][:10]}")
        self.stdout.write(f"Faculty links created {counts['faculty_assignments_created']}, removed {counts.get('faculty_assignments_removed', 0)}; "
                          f"offerings whose faculty changed: {len(changed)}; stored offerings now: {len(after)}")
        for key in sorted(changed)[:15]:
            self.stdout.write(f'  {key}: {before[key]} -> {after[key]}')
