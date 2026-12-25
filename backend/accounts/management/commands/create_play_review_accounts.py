"""Create two demo accounts for Google Play "App access" review.

1. A faculty account linked to a new Faculty record (inactive record, so it stays out of lists, reports, mail and generation).
2. A Timetable Coordinator account with no Faculty record, limited to one department.

Every run makes new emails and new random passwords. Passwords are written only to the --out file, never printed,
never logged and never stored in the repository. Without --yes nothing is written (dry run).

Local:  python manage.py create_play_review_accounts --department CSE --out F:\\secrets\\demo_accounts.txt --yes
Server: python manage.py create_play_review_accounts --department CSE --out /home/ubuntu/secrets/demo_accounts.txt --yes
"""
import os
import secrets
import string
from pathlib import Path

from django.conf import settings
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction
from django.utils import timezone

from accounts.models import Role, User
from faculty.models import Faculty
from institutions.models import Department

ALPHABET = string.ascii_letters + string.digits
DEFAULT_OUT = r'F:\secrets\demo_accounts.txt' if os.name == 'nt' else None


def random_password(user, length=20):
    """A random password that has upper case, lower case and digits and passes the project validators."""
    while True:
        password = ''.join(secrets.choice(ALPHABET) for _ in range(length))
        if not (any(c.islower() for c in password) and any(c.isupper() for c in password) and any(c.isdigit() for c in password)):
            continue
        try:
            validate_password(password, user)
        except ValidationError:
            continue
        return password


def unused_suffix(domain):
    while True:
        suffix = secrets.token_hex(3)
        emails = [f'play-review-{kind}-{suffix}@{domain}' for kind in ('faculty', 'coordinator')]
        if not User.objects.filter(email__in=emails).exists() and not Faculty.objects.filter(
                employee_code=f'PLAY-REVIEW-{suffix}'.upper()).exists():
            return suffix


def safe_out_path(raw):
    if not raw:
        raise CommandError('Give --out with a file path outside the repository, for example /home/ubuntu/secrets/demo_accounts.txt.')
    out = Path(raw).expanduser().resolve()
    repo = Path(settings.BASE_DIR).resolve().parent
    if out == repo or repo in out.parents:
        raise CommandError('The password file must be outside the repository, so it can never be committed.')
    if not out.parent.exists():
        raise CommandError(f'Folder {out.parent} does not exist. Create it first.')
    return out


def append_private(path, text):
    """Append to the file, created readable by the owner only where the OS supports it."""
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    with os.fdopen(fd, 'a', encoding='utf-8') as handle:
        handle.write(text)
    if os.name != 'nt':
        os.chmod(path, 0o600)


class Command(BaseCommand):
    help = 'Create a faculty and a coordinator demo account for Play review. Passwords go only to the --out file.'

    def add_arguments(self, parser):
        parser.add_argument('--department', required=True, help='Department code the demo accounts belong to.')
        parser.add_argument('--out', default=DEFAULT_OUT, help='Password file, outside the repository.')
        parser.add_argument('--email-domain', default='example.com',
                            help='Domain for the demo emails. The default never delivers mail to a real person.')
        parser.add_argument('--yes', action='store_true', help='Really create the accounts. Without it this is a dry run.')

    def handle(self, *args, **options):
        department = Department.objects.filter(code__iexact=options['department']).first()
        if department is None:
            codes = ', '.join(Department.objects.order_by('code').values_list('code', flat=True)) or 'none'
            raise CommandError(f"Department {options['department']!r} not found. Codes in this database: {codes}.")
        out = safe_out_path(options['out'])
        domain = options['email_domain'].strip().lstrip('@')
        suffix = unused_suffix(domain)
        faculty_email = f'play-review-faculty-{suffix}@{domain}'
        coordinator_email = f'play-review-coordinator-{suffix}@{domain}'
        database = connection.settings_dict.get('NAME')

        self.stdout.write(f'Database: {database}')
        self.stdout.write(f'Department: {department.code} ({department.name})')
        self.stdout.write(f'Faculty account: {faculty_email} (role Faculty, linked to an inactive Faculty record)')
        self.stdout.write(f'Coordinator account: {coordinator_email} (role Timetable Coordinator, no Faculty record, '
                          f'scope {department.code} only)')
        self.stdout.write(f'Password file: {out}')
        if not options['yes']:
            self.stdout.write(self.style.WARNING('Dry run. Nothing was created. Add --yes to create the accounts.'))
            return

        with transaction.atomic():
            faculty_user = User(email=faculty_email, first_name='Play Review', last_name='Faculty', role=Role.FACULTY,
                                must_change_password=False)
            faculty_password = random_password(faculty_user)
            faculty_user.set_password(faculty_password)
            faculty_user.save()
            Faculty.objects.create(user=faculty_user, name='Play Review Faculty', email=faculty_email,
                                   employee_code=f'PLAY-REVIEW-{suffix}'.upper(), initials='PRF',
                                   department=department, active=False)

            coordinator = User(email=coordinator_email, first_name='Play Review', last_name='Coordinator',
                               role=Role.TIMETABLE_COORDINATOR, must_change_password=False)
            coordinator_password = random_password(coordinator)
            coordinator.set_password(coordinator_password)
            coordinator.save()
            coordinator.managed_departments.set([department])

            # Written inside the transaction: if the file cannot be written, no account is created.
            append_private(out, (
                f'# Play review demo accounts, created {timezone.now():%Y-%m-%d %H:%M %Z}\n'
                f'# Database: {database}\n'
                f'# Department: {department.code}\n'
                f'faculty      {faculty_email}  {faculty_password}\n'
                f'coordinator  {coordinator_email}  {coordinator_password}\n\n'))

        self.stdout.write(self.style.SUCCESS(f'Created both accounts. Passwords are in {out} only, not shown here.'))
