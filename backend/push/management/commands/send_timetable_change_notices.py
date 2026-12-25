"""Run every minute (cron): send timetable change notices that are due, and retry failed ones with backoff.

    * * * * * cd /var/www/bbd-smart-scheduler/backend && venv/bin/python manage.py send_timetable_change_notices --quiet >> /home/ubuntu/logs/bbd-change-notices.log 2>&1

Safe to run from two places at once: each notice is claimed by one runner only.
"""
from django.core.management.base import BaseCommand

from push import change_notices


class Command(BaseCommand):
    help = 'Send due timetable change notices (run every minute from cron).'

    def add_arguments(self, parser):
        parser.add_argument('--quiet', action='store_true', help='Print nothing when nothing was due.')

    def handle(self, *args, quiet=False, **options):
        result = change_notices.process_due()
        if result['processed'] or result['released'] or not quiet:
            self.stdout.write(f"{result['processed']} change notice(s) sent or retried, {result['released']} stuck one(s) released.")
