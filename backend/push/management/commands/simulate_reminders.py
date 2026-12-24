"""Dry run: which reminders would one faculty member get at a given time? Sends nothing, writes nothing.

    python manage.py simulate_reminders --email someone@bbdu.ac.in --at "2026-12-28 09:50"
    python manage.py simulate_reminders --email someone@bbdu.ac.in --day 2026-12-28      (every reminder of that day)
"""
from datetime import datetime, timedelta

from django.core.management.base import BaseCommand, CommandError

from accounts.models import User
from push import reminders


class Command(BaseCommand):
    help = 'Show the class reminders a faculty member would get (no push, no log rows).'

    def add_arguments(self, parser):
        parser.add_argument('--email', required=True)
        parser.add_argument('--at', help='"YYYY-MM-DD HH:MM" academic time: reminders due at that minute.')
        parser.add_argument('--day', help='YYYY-MM-DD: every class of the day with the time its reminder goes out.')

    def handle(self, *args, email, at=None, day=None, **options):
        user = User.objects.filter(email__iexact=email).select_related('faculty_profile').first()
        faculty = getattr(user, 'faculty_profile', None) if user else None
        if faculty is None:
            raise CommandError('No faculty account with this email.')
        prefs = reminders.settings_for(user)
        self.stdout.write(f'{faculty.name}: reminders {"on" if prefs.class_reminders_enabled else "OFF"}, '
                          f'{prefs.lead_minutes} min before, quiet days {prefs.quiet_days}, time zone {reminders.zone().key}')
        if day:
            date = datetime.strptime(day, '%Y-%m-%d').date()
            if date.weekday() in (prefs.quiet_days or []):
                self.stdout.write('Quiet day: no reminders.')
            for alert in reminders.classes_on(faculty, date):
                title, body, _ = alert.message(faculty.name)
                when = (datetime.combine(date, alert.start) - timedelta(minutes=prefs.lead_minutes)).strftime('%H:%M')
                self.stdout.write(f'{when}  {title} | {body}{"  (lab block)" if alert.is_lab_block else ""}{"  (temporary)" if alert.is_temporary else ""}')
            return
        try:
            moment = datetime.strptime(at, '%Y-%m-%d %H:%M') if at else None
        except ValueError:
            raise CommandError('--at must look like "2026-12-28 09:50".') from None
        report = reminders.run(moment, dry_run=True, users=[user]) if moment else reminders.run(dry_run=True, users=[user])
        if not report:
            self.stdout.write('Nothing due at that time.')
        for row in report:
            self.stdout.write(f"{row['status']}: {row['data'].get('title', row['title'])} | {row['body']}")
            self.stdout.write(f"  data: {row['data']}")
