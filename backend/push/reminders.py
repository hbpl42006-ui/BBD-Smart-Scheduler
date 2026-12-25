"""Class reminders: "Class at 10:00 AM" a few minutes before each class, for faculty with the app.

How a reminder is chosen (all times in ACADEMIC_TIME_ZONE, Asia/Kolkata):
- The day's classes come from the live timetable with published temporary and training plans applied
  (resolve_effective_schedule), so a cancelled or moved class is not reminded and a training session is.
- LIB (library) periods and classes without this faculty member are never reminded.
- Classes that start together (a combined class for several sections) give one reminder listing every section.
- A practical over two periods, stored as one entry or as two back to back, gives one reminder for its first period.
- A reminder is due from (start - lead minutes) until the class starts, so a job that runs late still sends it once.
- ReminderLog keeps one row per (user, kind, date, start time): the every-minute job never repeats a reminder.
- Quiet days (Saturday and Sunday by default) and a switched-off setting send nothing.
- At most THROTTLE_PER_MINUTE pushes per faculty member per minute.
"""
import json
import re
from dataclasses import dataclass, field
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone

from academics.models import Section
from accounts.app_access import APP_ROLES
from accounts.models import User
from common.timefmt import fmt_time
from scheduling.models import TimeSlot
from scheduling.services import temporary_schedules as ts

from . import services
from .models import NotificationSettings, PushLog, ReminderLog

THROTTLE_PER_MINUTE = 3
KEEP_DAYS = 30
SKIP_TYPES = {'LIBRARY'}
SKIP_CODES = {'LIB'}


def zone():
    return ZoneInfo(getattr(settings, 'ACADEMIC_TIME_ZONE', 'Asia/Kolkata'))


def local(moment):
    """An aware datetime in the academic time zone (naive values are read as academic time)."""
    if timezone.is_naive(moment):
        return moment.replace(tzinfo=zone())
    return moment.astimezone(zone())


def settings_for(user):
    found, _ = NotificationSettings.objects.get_or_create(user=user)
    return found


def section_label(name):
    """'CSAI 2A' -> 'CSAI-2A' (same rule as the app)."""
    return re.sub(r'^([A-Za-z]+)[\s-]+(\d)', lambda m: f'{m.group(1).upper()}-{m.group(2)}', (name or '').strip())


@dataclass
class ClassAlert:
    date: object
    start: time
    end: time
    period: int
    sections: list
    course_code: str
    course_name: str
    room: str
    room_type: str  # classroom, lab or online
    is_lab_block: bool
    is_temporary: bool = False
    entry_ids: list = field(default_factory=list)

    @property
    def room_text(self):
        if self.room_type == 'online':
            return 'Online'
        if not self.room:
            return 'Room pending'
        return self.room if self.room_type == 'lab' else f'Room {self.room}'

    def message(self, faculty_name=''):
        title = f'Class at {fmt_time(self.start)}'
        body = ' | '.join(part for part in (', '.join(self.sections), self.course_name, self.room_text) if part)
        data = {
            'type': 'class_reminder', 'date': self.date.isoformat(), 'period': str(self.period),
            'sections': ', '.join(self.sections), 'section_list': json.dumps(self.sections),
            'course_code': self.course_code, 'course_name': self.course_name, 'room': self.room,
            'room_type': self.room_type, 'is_lab_block': 'true' if self.is_lab_block else 'false',
            'time_24h': self.start.strftime('%H:%M'), 'end_24h': self.end.strftime('%H:%M'),
            'faculty_name': faculty_name or '', 'title': title, 'body': body,
        }
        return title, body, data


def _clock(value):
    return datetime.strptime(value, '%H:%M').time()


def _practical(row):
    return row.get('entry_type') in ('PRACTICAL', 'LAB')


def _room_type(row):
    if row.get('delivery_mode') == 'ONLINE':
        return 'online'
    return 'lab' if re.match(r'^lab', row.get('room') or '', re.I) else 'classroom'


def _periods(rows):
    """{start_slot_id: period number} counting teaching periods (not breaks) in each slot template."""
    ids = {row['start_slot_id'] for row in rows if row.get('start_slot_id')}
    templates = set(TimeSlot.objects.filter(pk__in=ids).values_list('template_id', flat=True))
    numbers = {}
    for template in templates:
        teaching = [s for s in TimeSlot.objects.filter(template_id=template).order_by('order') if not s.is_break]
        numbers.update({str(s.pk): index + 1 for index, s in enumerate(teaching)})
    return numbers


def classes_on(faculty, day, version=None):
    """This faculty member's classes on `day`, merged into reminders (combined sections, lab blocks)."""
    from scheduling.services.sheet_sync import live_version
    version = version or live_version()
    if version is None or faculty is None:
        return []
    with ts.cached_base_entries():
        rows = ts.resolve_effective_schedule(version, day, faculty_id=faculty.pk)
    rows = [r for r in rows if r.get('entry_type') not in SKIP_TYPES and (r.get('course_code') or '').upper() not in SKIP_CODES]
    if not rows:
        return []
    names = {str(pk): name for pk, name in Section.objects.filter(pk__in={r['section_id'] for r in rows}).values_list('pk', 'name')}
    periods = _periods(rows)
    by_start = {}
    for row in rows:
        by_start.setdefault(row['start_time'], []).append(row)
    alerts = []
    for start in sorted(by_start):
        group = by_start[start]
        sections = sorted({section_label(names.get(r['section_id'], '') or r['section']) for r in group})
        codes = sorted({r.get('course_code') or '' for r in group})
        course = ' / '.join(sorted({(r.get('course_name') or r.get('title') or '').strip() for r in group} - {''}))
        rooms = sorted({r.get('room') or '' for r in group} - {''})
        first = group[0]
        practical = any(_practical(r) for r in group)
        alert = ClassAlert(
            date=day, start=_clock(start), end=max(_clock(r['end_time']) for r in group),
            period=periods.get(first.get('start_slot_id'), 0), sections=sections, course_code=', '.join(c for c in codes if c),
            course_name=course, room=', '.join(rooms), room_type=_room_type(first),
            is_lab_block=practical and max(r.get('block_length') or 1 for r in group) > 1,
            is_temporary=any(r.get('is_temporary') for r in group), entry_ids=[r['entry_id'] for r in group])
        previous = alerts[-1] if alerts else None
        # The second period of a practical stored as two single entries continues the first: no new reminder.
        if (previous and practical and previous.end == alert.start and previous.sections == alert.sections
                and previous.course_code == alert.course_code and previous.room == alert.room):
            previous.end, previous.is_lab_block = alert.end, True
            previous.entry_ids += alert.entry_ids
            continue
        alerts.append(alert)
    return alerts


def due(faculty, now, prefs=None, version=None):
    """Reminders that should go out at `now` (aware) for this faculty member: lead window reached, class not started."""
    now = local(now)
    prefs = prefs or (settings_for(faculty.user) if faculty.user_id else NotificationSettings())
    if not prefs.class_reminders_enabled or now.weekday() in (prefs.quiet_days or []):
        return []
    lead = timedelta(minutes=prefs.lead_minutes or 10)
    ready = []
    for alert in classes_on(faculty, now.date(), version):
        starts = datetime.combine(alert.date, alert.start, tzinfo=zone())
        if starts - lead <= now < starts:
            ready.append(alert)
    return ready


def digest_due(faculty, now, prefs, version=None):
    """(title, body, data, digest time) for the morning digest when due now, else None."""
    now = local(now)
    if not prefs.morning_digest_enabled or now.weekday() in (prefs.quiet_days or []):
        return None
    at = datetime.combine(now.date(), prefs.digest_time, tzinfo=zone())
    if not at <= now < at + timedelta(hours=2):
        return None
    alerts = classes_on(faculty, now.date(), version)
    if not alerts:
        return None
    count = len(alerts)
    title = f'Today: {count} class{"es" if count != 1 else ""}'
    body = f'First at {fmt_time(alerts[0].start)} | {", ".join(alerts[0].sections)} | {alerts[0].room_text}'
    return title, body, {'type': 'morning_digest', 'date': now.date().isoformat(), 'count': str(count)}, prefs.digest_time


def candidates():
    """Faculty users who could get a reminder: active, linked to a faculty record, with a registered phone."""
    users = User.objects.filter(role__in=APP_ROLES, is_active=True, faculty_profile__isnull=False,
                                device_tokens__active=True).distinct().select_related('faculty_profile')
    test_email = (getattr(settings, 'PUSH_TEST_USER_EMAIL', '') or '').strip()
    if test_email:
        users = users.filter(email__iexact=test_email)
    return users


def throttled(user, now):
    recent = PushLog.objects.filter(user=user, kind__in=('class_reminder', 'morning_digest'),
                                    created_at__gte=now - timedelta(minutes=1)).exclude(status=PushLog.Status.SKIPPED)
    return recent.count() >= THROTTLE_PER_MINUTE


def _claim(user, kind, day, start, title, body):
    """Insert the ReminderLog row first; a second job (or a second run) loses the race and sends nothing."""
    try:
        with transaction.atomic():
            return ReminderLog.objects.create(user=user, kind=kind, date=day, slot_start=start, title=title, body=body)
    except IntegrityError:
        return None


def run(now=None, *, dry_run=False, users=None, version=None):
    """One pass of the every-minute job. Returns a list of dicts describing what was (or would be) sent."""
    from scheduling.services.sheet_sync import live_version
    now = local(now or timezone.now())
    version = version or live_version()
    report = []
    if version is None:
        return report
    for user in (users if users is not None else candidates()):
        faculty = getattr(user, 'faculty_profile', None)
        if faculty is None:
            continue
        prefs = settings_for(user)
        name = faculty.name or user.get_full_name()
        jobs = [(ReminderLog.Kind.CLASS, 'class_reminder', alert.start) + alert.message(name) for alert in due(faculty, now, prefs, version)]
        digest = digest_due(faculty, now, prefs, version)
        if digest:
            title, body, data, at = digest
            jobs.append((ReminderLog.Kind.DIGEST, 'morning_digest', at, title, body, data))
        for kind, push_kind, start, title, body, data in jobs:
            row = {'user': user.email, 'kind': kind, 'date': now.date().isoformat(), 'start': start.strftime('%H:%M'),
                   'title': title, 'body': body, 'data': data}
            if ReminderLog.objects.filter(user=user, kind=kind, date=now.date(), slot_start=start).exists():
                report.append({**row, 'status': 'already sent'})
                continue
            if dry_run:
                report.append({**row, 'status': 'would send'})
                continue
            if throttled(user, timezone.now()):
                report.append({**row, 'status': 'throttled, next minute'})
                continue
            log = _claim(user, kind, now.date(), start, title, body)
            if log is None:
                report.append({**row, 'status': 'already sent'})
                continue
            # Data-only, high priority: the app speaks the reminder and shows its own notification with the chosen sound.
            summary = services.send_now([user.pk], kind=push_kind, title='', body=body, data=data, channel='reminder')
            ReminderLog.objects.filter(pk=log.pk).update(sent=summary['sent'], skipped=summary['skipped'], failed=summary['failed'])
            report.append({**row, 'status': 'sent' if summary['sent'] else 'skipped' if summary['skipped'] else 'failed', **summary})
    return report


def cleanup(now=None):
    """Forget reminder rows older than KEEP_DAYS days."""
    cutoff = local(now or timezone.now()).date() - timedelta(days=KEEP_DAYS)
    deleted, _ = ReminderLog.objects.filter(date__lt=cutoff).delete()
    return deleted


def sample(faculty, now=None):
    """The next class (today or the coming days) as a reminder, for the Test reminder button. Falls back to a demo."""
    now = local(now or timezone.now())
    for offset in range(8):
        day = now.date() + timedelta(days=offset)
        for alert in classes_on(faculty, day):
            if offset or datetime.combine(day, alert.start, tzinfo=zone()) > now:
                return alert
    return ClassAlert(date=now.date(), start=time(10, 0), end=time(11, 0), period=2, sections=['CSAI-2A'], course_code='DEMO',
                      course_name='Operating Systems', room='406', room_type='classroom', is_lab_block=False)
