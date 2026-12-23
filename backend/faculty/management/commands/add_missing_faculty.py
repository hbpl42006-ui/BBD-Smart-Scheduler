from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from faculty.models import Faculty
from institutions.models import Department
from scheduling.services.sheet_sync import SheetSyncError, backup_database

# Names are exactly as the Google Sheet writes them, so the sync can match them by full name.
MISSING = [
    {'name': 'Dr. Gaurav Kant', 'employee_code': '8874015355'},
    {'name': 'Ms. Abha Verma', 'employee_code': '7571864656'},
]
DEPARTMENT_CODE = 'CSE'


def initials(name):
    words = [w for w in name.replace('.', ' ').split() if w.lower() not in {'dr', 'mr', 'ms', 'mrs', 'prof'}]
    return ''.join(w[0].upper() for w in words)


class Command(BaseCommand):
    help = ('Add faculty who teach in the sheet but are not in the Faculty table. Dry run by default; '
            '--commit takes a database backup first. The email is left empty: fill it in later.')

    def add_arguments(self, parser):
        parser.add_argument('--commit', action='store_true')

    def handle(self, *args, **options):
        department = Department.objects.filter(code=DEPARTMENT_CODE).first()
        if not department:
            raise CommandError(f'Department {DEPARTMENT_CODE} not found.')
        todo = []
        for item in MISSING:
            same_code = Faculty.objects.filter(employee_code=item['employee_code']).first()
            same_name = Faculty.objects.filter(name__iexact=item['name']).first()
            if same_code or same_name:
                found = same_code or same_name
                self.stdout.write(f"SKIP {item['name']}: already exists as {found.name} ({found.employee_code}).")
            else:
                todo.append(item)
                self.stdout.write(f"ADD  {item['name']}  code {item['employee_code']}  department {department.name}  "
                                  f"initials {initials(item['name'])}  email EMPTY (fill in later)")
        if not options['commit']:
            self.stdout.write(f'Dry run: nothing was changed. {len(todo)} would be added. Use --commit to write.')
            return
        if not todo:
            self.stdout.write('Nothing to add.')
            return
        try:
            backup = backup_database('add_missing_faculty')
        except SheetSyncError as error:
            raise CommandError(str(error)) from error
        with transaction.atomic():
            for item in todo:
                Faculty.objects.create(name=item['name'], employee_code=item['employee_code'], department=department,
                                       initials=initials(item['name']), email='', active=True)
        self.stdout.write(f'Added {len(todo)} faculty. Backup: {backup}')
