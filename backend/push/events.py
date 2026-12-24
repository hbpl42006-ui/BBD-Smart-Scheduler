"""Which faculty get a push for which event. Each function only picks recipients and words; services.queue sends."""
from faculty.models import Faculty
from scheduling.models import ScheduleEntry, ScheduleEntryFaculty, TemporaryScheduleBlock
from scheduling.services import temporary_schedules as ts

from . import services


def _users_of(faculty_ids):
    return list(Faculty.objects.filter(pk__in=list(faculty_ids), active=True, user__isnull=False).values_list('user_id', flat=True))


def timetable_published(version, faculty_ids=None):
    """A new timetable version is live: the chosen faculty (or everyone with classes in it) get one push."""
    ids = set(faculty_ids) if faculty_ids else set(
        ScheduleEntryFaculty.objects.filter(schedule_entry__version=version).values_list('faculty_id', flat=True))
    services.queue(_users_of(ids), kind='timetable_published', title='Timetable updated',
                   body='A new timetable is published. Tap to see your week.',
                   data={'type': 'timetable_published', 'version_id': str(version.pk)}, channel='timetable')


def affected_faculty(plan):
    """Faculty who take a session of this plan, or whose regular class in a plan section is replaced by it."""
    ids = set(TemporaryScheduleBlock.objects.filter(plan=plan).values_list('faculty__pk', flat=True)) - {None}
    blocks = TemporaryScheduleBlock.objects.filter(plan=plan, override_regular_class=True).select_related('start_slot__template')
    for block in blocks:
        weekday = block.specific_date.weekday() if block.specific_date else block.weekday
        occupied = {slot.pk for slot in ts.slots(block.start_slot, block.block_length)}
        entries = ScheduleEntry.objects.filter(version=plan.base_timetable_version, section_id=block.section_id, weekday=weekday) \
            .select_related('start_slot__template').prefetch_related('faculty_assignments', 'start_slot__template__slots')
        for entry in entries:
            if occupied & {slot.pk for slot in ts.slots(entry.start_slot, entry.block_length)}:
                ids.update(link.faculty_id for link in entry.faculty_assignments.all())
    return ids


def temporary_plan_published(plan):
    """A published training or temporary plan changes some classes: only the faculty it affects get a push."""
    when = plan.start_date.strftime('%d %b') if plan.start_date == plan.end_date else f"{plan.start_date:%d %b} to {plan.end_date:%d %b}"
    services.queue(_users_of(affected_faculty(plan)), kind='temporary_plan', title=plan.title[:120],
                   body=f'{when}: some of your classes change. Tap to see what changed.',
                   data={'type': 'temporary_plan', 'plan_id': str(plan.pk)}, channel='timetable')
