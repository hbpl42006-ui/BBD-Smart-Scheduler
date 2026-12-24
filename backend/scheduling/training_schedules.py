"""Training schedules: one row per section (shift + room), stored as a TRAINING temporary plan."""
import re
from datetime import date, time

from django.db import transaction
from django.http import HttpResponse
from django.utils import timezone
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from academics.models import Section
from rooms.models import Room
from scheduling.models import ScheduleEntry, TemporaryScheduleBlock, TemporarySchedulePlan, TimetableVersion
from scheduling.services import faculty_mail
from scheduling.services.audit import record
from scheduling.services.temporary_schedules import cached_base_entries, dates, plan_impact, resolved_objects, slots
from scheduling.temporary_views import PUBLISHERS, _can_manage
from scheduling.timetable_book import PAGE_H, PAGE_W, _Canvas, _build_pdf, build_timetable_book
from common.timefmt import fmt_time

SHIFTS = {'MORNING': (time(10, 0), '10:00 AM - 01:00 PM', 'Morning'),
          'EVENING': (time(14, 0), '02:00 PM - 05:00 PM', 'Evening')}
PERIODS = 3


def room_key(code):
    """506 and Lab506 are the same physical room."""
    return re.sub(r'^lab[ -]*(?=\d{3})', '', code.strip(), flags=re.IGNORECASE).replace(' ', '').replace('-', '').upper()


def _version():
    return TimetableVersion.objects.select_related('timetable').filter(
        status='PUBLISHED', timetable__active=True).order_by('-published_at', '-version_no').first()


def _shift_slot(version, shift):
    entry = version.entries.select_related('start_slot__template').first()
    if not entry:
        return None
    start = entry.start_slot.template.slots.filter(start_time=SHIFTS[shift][0]).first()
    return start if start and len(slots(start, PERIODS)) == PERIODS else None


def _alias_conflicts(plan):
    """Clashes between two names of one physical room, which the id based validator cannot see."""
    found = {}
    for day in dates(plan.start_date, plan.end_date):
        kept, chosen = resolved_objects(plan.base_timetable_version, day, include_plan=plan)
        busy = [(e.room, {s.pk for s in slots(e.start_slot, e.block_length)}, str(e.section), None) for e in kept if e.room_id]
        busy += [(b.room, ids, str(b.section), b.pk) for b, ids in chosen if b.room_id]
        for block, ids in chosen:
            if block.plan_id != plan.pk or not block.room_id:
                continue
            for room, other_ids, section, other in busy:
                if room.pk != block.room_id and other != block.pk and ids & other_ids \
                        and room_key(room.code) == room_key(block.room.code):
                    found[(block.pk, section)] = (f'{block.section.name}: room {block.room.code} is the same room as '
                                                  f'{room.code}, used by {section} on {day:%d/%m/%Y}.')
    return list(found.values())


@cached_base_entries()
def _problems(plan):
    impact = plan_impact(plan)
    names = {str(s.pk): s.name for s in plan.sections.all()}
    rooms = {str(b.pk): b.room.code for b in plan.blocks.select_related('room') if b.room_id}
    errors = {}
    busy = {str(e.pk): e for e in ScheduleEntry.objects.filter(
        pk__in=[item['entry_id'] for item in impact['conflicts'] if item.get('entry_id')]
    ).select_related('section', 'course_offering__course', 'start_slot')}
    for item in impact['conflicts']:
        who = names.get(item.get('section'), '')
        room = rooms.get(item.get('block_id'), '')
        entry = busy.get(item.get('entry_id'))
        if entry and item['code'] == 'ROOM_CONFLICT':
            course = entry.course_offering.course
            day = date.fromisoformat(item['date'])
            text = (f'{who}: room {room} is used by {entry.section.name} ({course.short_code or course.code}) '
                    f'on {day:%A} from {fmt_time(entry.start_slot.start_time)}.')
            errors.setdefault(text, text)
            continue
        text = f"{who} {room}: {item['message']}".strip()
        errors.setdefault(text, f"{text} ({item['date']})" if item.get('date') else text)
    return list(errors.values()) + _alias_conflicts(plan), impact


class _DryRun(Exception):
    pass


def _row_data(plan):
    rows = {}
    for block in plan.blocks.all():
        shift = 'MORNING' if block.start_slot.start_time == SHIFTS['MORNING'][0] else 'EVENING'
        rows[(shift, block.section.name)] = {'section': block.section.name, 'students': block.section.student_strength,
            'shift': shift, 'room': block.room.code if block.room_id else '', 'trainer': block.trainer_name}
    return [rows[key] for key in sorted(rows, key=lambda k: (k[0] != 'MORNING', k[1]))]


def _plans():
    return TemporarySchedulePlan.objects.filter(event_type='TRAINING').prefetch_related(
        'blocks__section', 'blocks__room', 'blocks__start_slot')


def _summary(plan):
    rows = _row_data(plan)
    return {'id': str(plan.pk), 'title': plan.title, 'status': plan.status, 'start_date': plan.start_date.isoformat(),
            'end_date': plan.end_date.isoformat(), 'trainer': rows[0]['trainer'] if rows else '', 'rows': rows}


class TrainingSchedules(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        if not _can_manage(request):
            return Response({'detail': 'Permission denied.'}, status=403)
        version = _version()
        sections = Section.objects.filter(semester=version.timetable.semester).order_by('year', 'name') if version else []
        return Response({
            'can_publish': request.user.is_superuser or request.user.role in PUBLISHERS,
            'sections': [{'id': str(s.pk), 'name': s.name, 'year': s.year, 'students': s.student_strength} for s in sections],
            'rooms': [{'id': str(r.pk), 'code': r.code, 'capacity': r.capacity}
                      for r in Room.objects.filter(active=True).order_by('code')],
            'plans': [_summary(plan) for plan in _plans()],
            'email_configured': faculty_mail.configured(),
            'email_by_default': bool(faculty_mail.automatic()),
        })

    def post(self, request):
        """action=check validates without saving; action=publish saves and publishes a valid schedule."""
        publish = request.data.get('action') == 'publish'
        if not _can_manage(request) or publish and not (request.user.is_superuser or request.user.role in PUBLISHERS):
            return Response({'detail': 'Permission denied.'}, status=403)

        def bad(message):
            return Response({'detail': message}, status=400)

        version = _version()
        if not version:
            return bad('There is no published timetable.')
        title = str(request.data.get('title', '')).strip()
        trainer = str(request.data.get('trainer', '')).strip()
        rows = request.data.get('rows')
        try:
            start = date.fromisoformat(request.data['start_date'])
            end = date.fromisoformat(request.data['end_date'])
        except (KeyError, TypeError, ValueError):
            return bad('Enter valid start and end dates.')
        if not title or len(title) > 200 or len(trainer) > 200:
            return bad('Enter a title (and trainer) of at most 200 characters.')
        if not start <= end or (end - start).days > 92:
            return bad('The end date must be on or after the start date, within 3 months.')
        weekdays = sorted({d.weekday() for d in dates(start, end) if d.weekday() < 5})
        if not weekdays:
            return bad('The date range has no working day (Monday to Friday).')
        if not isinstance(rows, list) or not rows:
            return bad('Add at least one section.')
        sections = {str(s.pk): s for s in Section.objects.filter(semester=version.timetable.semester)}
        rooms = {str(r.pk): r for r in Room.objects.filter(active=True)}
        starts = {shift: _shift_slot(version, shift) for shift in SHIFTS}
        parsed, warnings, seen = [], [], set()
        for number, row in enumerate(rows, 1):
            row = row if isinstance(row, dict) else {}
            section, room = sections.get(str(row.get('section'))), rooms.get(str(row.get('room')))
            shift = row.get('shift')
            if not section or not room or shift not in SHIFTS or not starts[shift]:
                return bad(f'Row {number}: choose a section, shift and room.')
            if (section.pk, shift) in seen:
                return bad(f'Row {number}: {section.name} is listed twice for the same shift.')
            seen.add((section.pk, shift))
            if section.student_strength > room.capacity:
                warnings.append(f'{section.name} has {section.student_strength} students but {room.code} seats {room.capacity}.')
            parsed.append((section, shift, room))
        errors, impact = [], {}
        keys = [(room_key(room.code), shift) for _, shift, room in parsed]
        for section, shift, room in parsed:
            if keys.count((room_key(room.code), shift)) > 1:
                errors.append(f'{section.name}: room {room.code} is given to two batches in the {SHIFTS[shift][2]} shift.')
        email_faculty, emailing = request.data.get('email_faculty'), 0
        if email_faculty is None:
            email_faculty = faculty_mail.automatic()
        if publish and email_faculty is True and not faculty_mail.configured():
            return bad('Email is not set up on this server. Untick the email box to publish.')
        try:
            with transaction.atomic():
                plan = TemporarySchedulePlan.objects.create(base_timetable_version=version, title=title,
                    event_type='TRAINING', start_date=start, end_date=end, created_by=request.user)
                plan.sections.set({section for section, _, _ in parsed})
                TemporaryScheduleBlock.objects.bulk_create([TemporaryScheduleBlock(
                    plan=plan, section=section, weekday=weekday, start_slot=starts[shift], block_length=PERIODS,
                    event_type='TRAINING', title=title, room=room, trainer_name=trainer, override_regular_class=True)
                    for section, shift, room in parsed for weekday in weekdays])
                found, impact = _problems(plan)
                errors += found
                if errors or not publish:
                    raise _DryRun
                plan.status, plan.published_at = 'PUBLISHED', timezone.now()
                plan.published_impact = impact
                plan.save(update_fields=['status', 'published_at', 'published_impact', 'updated_at'])
                record('TEMPORARY_PLAN_PUBLISHED', request.user, timetable=version.timetable, version=version,
                       entity_type='TemporarySchedulePlan', entity_id=plan.pk, metadata={'plan_id': str(plan.pk)})
                from push import events as push_events
                push_events.temporary_plan_published(plan)
                if email_faculty is True:
                    emailing = faculty_mail.queue_training(plan, request.user)
        except _DryRun:
            pass
        published = publish and not errors
        return Response({'published': published, 'emailing': emailing if published else 0, 'errors': errors, 'warnings': warnings,
            'working_days': sum(d.weekday() < 5 for d in dates(start, end)),
            'replaced_periods': impact.get('affected_regular_periods', 0)}, status=201 if published else 200)


def _pdf_pages(plan):
    days = sum(d.weekday() < 5 for d in dates(plan.start_date, plan.end_date))
    data = _summary(plan)
    widths = [45, 180, 90, 220, 90, 110]
    left = (PAGE_W - sum(widths)) / 2
    head = ['S.No.', 'Section', 'Students', 'Timing', 'Shift', 'Room']
    pages = []
    for first in range(0, max(len(data['rows']), 1), 18):
        canvas = _Canvas()

        def line(y, values, fill=(1, 1, 1), bold=False):
            x = left
            for width, value in zip(widths, values):
                canvas.rect(x, y, width, 22, fill)
                canvas.fitted(x, y + 7, width, value, 10, bold)
                x += width

        headings = ['Babu Banarasi Das University', plan.title,
                    f"{data['trainer']}  |  {plan.start_date:%d/%m/%Y} to {plan.end_date:%d/%m/%Y} ({days} working days)".strip(' |')]
        for index, (text, size) in enumerate(zip(headings, (16, 13, 11))):
            canvas.fitted(left, PAGE_H - 45 - index * 20, sum(widths), text, size, True)
        line(PAGE_H - 135, head, (1.0, 0.8, 0.0), True)
        for index, row in enumerate(data['rows'][first:first + 18]):
            timing, shift = SHIFTS[row['shift']][1:]
            line(PAGE_H - 157 - index * 22, [first + index + 1, row['section'], row['students'], timing, shift, row['room']])
        pages.append(canvas.commands)
    return pages


def _section_trainings(plan):
    """Training boxes per section of this plan, including other trainings published for the same dates."""
    blocks = TemporaryScheduleBlock.objects.filter(
        plan__event_type='TRAINING', plan__status='PUBLISHED', plan__base_timetable_version=plan.base_timetable_version_id,
        plan__start_date__lte=plan.end_date, plan__end_date__gte=plan.start_date,
    ) | TemporaryScheduleBlock.objects.filter(plan=plan)
    mine = set(plan.blocks.values_list('section_id', flat=True))
    grouped = {}
    for block in blocks.filter(section_id__in=mine, weekday__isnull=False).select_related('plan', 'room'):
        code = block.room.code if block.room_id else ''
        room = f'({code.upper()})' if code.lower().startswith('lab') else f'(ROOM NO - {code})' if code else ''
        title = block.plan.title.upper()
        if block.trainer_name and block.trainer_name.upper() not in title:
            title = f'{block.trainer_name.upper()} {title}'
        period = f'{block.plan.start_date:%d/%m/%Y} to {block.plan.end_date:%d/%m/%Y}'
        key = (block.section_id, block.start_slot_id, block.block_length, (title, room, period))
        grouped.setdefault(key, set()).add(block.weekday)
    result = {}
    for (section, start, length, lines), days in grouped.items():
        result.setdefault(section, []).append((days, start, length, list(lines)))
    return result


class TrainingSectionTimetablesPdf(APIView):
    """Each training section's weekly timetable with the training shown as a merged box."""
    permission_classes = [IsAuthenticated]

    def get(self, request, plan_id):
        if not _can_manage(request):
            return Response({'detail': 'Permission denied.'}, status=403)
        plan = _plans().select_related('base_timetable_version__timetable__semester__session').filter(pk=plan_id).first()
        if not plan:
            return Response({'detail': 'Training schedule not found.'}, status=404)
        built = build_timetable_book(plan.sections.all(), plan.base_timetable_version, _section_trainings(plan))
        if not built:
            return Response({'detail': 'No timetable found for these sections.'}, status=404)
        response = HttpResponse(built[0], content_type='application/pdf')
        response['Content-Disposition'] = 'attachment; filename="Training_Section_Timetables.pdf"'
        return response


class TrainingSchedulePdf(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, plan_id):
        if not _can_manage(request):
            return Response({'detail': 'Permission denied.'}, status=403)
        plan = _plans().filter(pk=plan_id).first()
        if not plan:
            return Response({'detail': 'Training schedule not found.'}, status=404)
        response = HttpResponse(_build_pdf(_pdf_pages(plan)), content_type='application/pdf')
        response['Content-Disposition'] = 'attachment; filename="Training_Schedule.pdf"'
        return response
