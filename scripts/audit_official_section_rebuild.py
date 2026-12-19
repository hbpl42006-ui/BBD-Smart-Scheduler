import re

import openpyxl
from academics.models import CourseOffering, Section
from common.models import TimeSlot
from faculty.models import Faculty
from rooms.models import Room
from scheduling.models import TimetableVersion


WORKBOOK = r"F:\BBD Time scheduler data\original data bbd\Odd Sem TT Session (2026-27)  (1).xlsx"
SHEETS = {
    "CS3G": "CS 3G",
    "CS3H": "CS 3H",
    "CSE(AI)3A": "CSAI 3A",
    "CSE(AI)3C": "CSAI 3C",
    "CSE(AI)3F": "CSAI 3F",
    "CSE(AI)3H": "CSAI 3H",
    "CSE(IOTBC)3A": "IOTBC 3A",
}
DAY_ROWS = {"Mon": (0, 7), "Tue": (1, 8), "Wed": (2, 9), "Thu": (3, 10), "Fri": (4, 11)}


def clean(value):
    return re.sub(r"\s+", " ", str(value or "")).strip()


def norm(value):
    return "".join(character.lower() for character in str(value or "") if character.isalnum())


version = TimetableVersion.objects.get(pk="0f603419-52ed-4331-9336-3a624d8bde44")
workbook = openpyxl.load_workbook(WORKBOOK, data_only=True, read_only=False)
template = version.entries.select_related("start_slot__template").first().start_slot.template
time_slots = list(TimeSlot.objects.filter(template=template).order_by("order"))
rooms = {norm(room.code): room for room in Room.objects.filter(active=True)}
faculty = {norm(person.name): person for person in Faculty.objects.filter(active=True)}
print("TEMPLATE SLOTS", [(slot.label, slot.is_break) for slot in time_slots])

for sheet_name, section_name in SHEETS.items():
    section = Section.objects.get(name=section_name, semester=version.timetable.semester)
    sheet = workbook[sheet_name]
    metadata = {}
    for row in range(14, sheet.max_row + 1):
        code = clean(sheet.cell(row, 3).value)
        pattern = clean(sheet.cell(row, 7).value)
        teacher = clean(sheet.cell(row, 9).value)
        if code and pattern:
            metadata[pattern] = (code, teacher)
    merged = {(area.min_row, area.min_col): area.max_col
              for area in sheet.merged_cells.ranges
              if area.min_row in [row for _, row in DAY_ROWS.values()] and area.max_row == area.min_row}
    official = []
    issues = []
    col = 3
    if len(time_slots) != 8:
        issues.append("expected 8 template slots, found {}".format(len(time_slots)))
    for day_name, (weekday, row) in DAY_ROWS.items():
        col = 3
        while col <= 10:
            text = clean(sheet.cell(row, col).value)
            if not text or text in {"L", "U", "N", "C", "H", "LIB"}:
                col += 1
                continue
            pattern = next((key for key in sorted(metadata, key=len, reverse=True)
                            if text.startswith(key)), None)
            if pattern is None:
                issues.append("unmapped cell {}{}={!r}".format(sheet.cell(row, col).coordinate, row, text))
                col += 1
                continue
            code, teacher_name = metadata[pattern]
            end_col = merged.get((row, col), col)
            raw_room = clean(text[len(pattern):]).strip(" /")
            offering_rows = list(CourseOffering.objects.filter(
                section=section, course__code=code, active=True
            ).select_related("course"))
            teacher = faculty.get(norm(teacher_name))
            room = rooms.get(norm(raw_room)) if raw_room else None
            if len(offering_rows) != 1:
                issues.append("{} {}: {} matching offerings".format(day_name, pattern, len(offering_rows)))
            if not teacher:
                issues.append("{} {}: faculty {!r} not matched".format(day_name, code, teacher_name))
            if raw_room and not room:
                issues.append("{} {}: room {!r} not matched".format(day_name, code, raw_room))
            for period_col in range(col, end_col + 1):
                slot_index = period_col - 3
                if slot_index >= len(time_slots):
                    issues.append("{} {}: slot column {} outside template".format(day_name, code, period_col))
                    continue
                if time_slots[slot_index].is_break:
                    issues.append("{} {} spans lunch slot".format(day_name, code))
                    continue
                if len(offering_rows) == 1 and teacher and (not raw_room or room):
                    official.append({
                        "section": section,
                        "offering": offering_rows[0],
                        "weekday": weekday,
                        "slot": time_slots[slot_index],
                        "room": room,
                        "faculty": teacher,
                        "entry_type": "PRACTICAL" if pattern.startswith("P/") else "LECTURE",
                        "source": (day_name, text, raw_room, teacher_name),
                    })
            col = end_col + 1

    per_course = {}
    for item in official:
        per_course[item["offering"].course.code] = per_course.get(item["offering"].course.code, 0) + 1
    old_entries = list(version.entries.filter(section=section).select_related("course_offering__course"))
    old_counts = {}
    for item in old_entries:
        code = item.course_offering.course.code
        old_counts[code] = old_counts.get(code, 0) + item.block_length
    print("\nSECTION", section_name, "official periods", len(official), "current entries", len(old_entries))
    for offering in CourseOffering.objects.filter(section=section, active=True).select_related("course").order_by("course__code"):
        count = per_course.get(offering.course.code, 0)
        old = old_counts.get(offering.course.code, 0)
        if count or old:
            print(" ", offering.course.code, "official", count, "required", offering.weekly_periods,
                  "current", old, "block", offering.required_block_size,
                  "remainder", offering.allow_remainder_period)
    print("ISSUES", len(issues))
    for issue in issues:
        print(" !", issue)
