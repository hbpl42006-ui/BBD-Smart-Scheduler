"""Run every minute (cron): send class reminders and morning digests that are due, then forget rows older than 30 days.

    * * * * * cd /var/www/bbd-smart-scheduler/backend && venv/bin/python manage.py send_class_reminders >> /var/log/bbd-reminders.log 2>&1
"""
from django.core.management.base import BaseCommand

from push import reminders


class Command(BaseCommand):
    help = 'Send due class reminders (run every minute from cron).'

    def add_arguments(self, parser):
        parser.add_argument('--quiet', action='store_true', help='Print nothing when nothing was due.')

    def handle(self, *args, quiet=False, **options):
        report = reminders.run()
        removed = reminders.cleanup()
        for row in report:
            self.stdout.write(f"{row['status']:<10} {row['user']} {row['date']} {row['start']} {row['kind']}: {row['title'] or row['data'].get('title', '')} | {row['body']}")
        if report or not quiet:
            self.stdout.write(f'{len(report)} reminder(s) checked, {removed} old row(s) removed.')
