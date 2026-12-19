"""Create a traceable timetable-import workbook from the official section grid.

This deliberately does not guess ambiguous faculty, room, or offering mappings.
It preserves the official workbook and adds flat importer rows plus review tabs.
"""
from __future__ import annotations

import re
from pathlib import Path

import openpyxl
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter


SOURCE = Path(r"F:\BBD Time scheduler data\live data\Odd Sem TT Session (2026-27)  (1).xlsx")
FACULTY_SOURCE = Path(r"F:\BBD Time scheduler data\live data\faculty (1).xlsx")
OUTPUT = Path(r"F:\BBD Smart Scheduler\artifacts\BBDU_Official_Timetable_Import_REVISED_DRAFT.xlsx")
DAYS = [("Monday", 7), ("Tuesday", 8), ("Wednesday", 9), ("Thursday", 10), ("Friday", 11)]
GRID_COLUMNS = range(3, 11)
PERIOD_LABELS = ["09:00-10:00", "10:00-11:00", "11:00-12:00", "12:00-13:00",
                 "LUNCH", "14:00-15:00", "15:00-16:00", "16:00-17:00"]
NON_CLASS = {"L", "U", "N", "C", "H", "LIB"}
HEADERS = ["Section", "Course Code", "Credit", "Employee Code", "Faculty Name", "Day",
           "Time Slot", "Room No.", "Entry Type", "Block Length"]


def clean(value):
    return re.sub(r"\s+", " ", str(value or "")).strip()


def norm(value):
    return "".join(ch.lower() for ch in str(value or "") if ch.isalnum())


def room_code(raw):
    """Normalize display punctuation, without treating similar codes as equal."""
    return re.sub(r"[\s-]+", "", clean(raw)).upper()


def main():
    if not SOURCE.is_file() or not FACULTY_SOURCE.is_file():
        raise FileNotFoundError("Official timetable and faculty workbook must both be present")
    wb = openpyxl.load_workbook(SOURCE, data_only=True)
    import_ws = wb.create_sheet("Timetable Import")
    import_ws.append(HEADERS)
    review = wb.create_sheet("Import Mapping Review")
    review.append(["Status", "Source Sheet", "Cell", "Section", "Day", "Period(s)",
                   "Cell Text", "Course Code", "Faculty Name", "Room", "Reason"])
    offdays = wb.create_sheet("Official OFF Days")
    offdays.append(["Section", "OFF day", "Source Sheet", "Evidence"])
    offday_map = {"CS 3G": "Wednesday", "CS 3H": "Thursday", "CSAI 3A": "Monday",
                  "CSAI 3C": "Friday", "CSAI 3F": "Thursday", "CSAI 3H": "Tuesday",
                  "IOTBC 3A": "Friday"}
    for section, day in offday_map.items():
        source_sheet = section
        offdays.append([section, day, source_sheet, "User-confirmed official weekly OFF day"])

    readme = wb.create_sheet("STATUS - NOT READY", 0)
    readme.append(["NOT IMPORT READY — REVIEW REQUIRED"])
    readme.append(["This is a full-workbook conversion attempt; inspect the mapping review and preview before use."])
    readme.append(["Do not upload/import until every unresolved row is corrected and the preview is clean."])
    readme.append(["The selected local v7 is already populated (1,692 entries); importing into it would cause clashes/duplicates."])
    readme.append(["Use the Timetable Import sheet only after resolving every Import Mapping Review item and choosing an empty draft version."])

    # Resolve exact IDs against the local project database. This is read-only;
    # ambiguity is reported instead of guessed.
    import os
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    import django
    django.setup()
    from academics.models import CourseOffering, Section as DbSection
    from faculty.models import Faculty
    from rooms.models import Room
    from scheduling.models import TimetableVersion
    from common.course_offering_import import canonical_room_code

    version = TimetableVersion.objects.get(pk="0f603419-52ed-4331-9336-3a624d8bde44")
    db_sections = {s.name: s for s in DbSection.objects.filter(semester=version.timetable.semester)}
    active_faculty = list(Faculty.objects.filter(active=True))
    active_rooms = list(Room.objects.filter(active=True))
    faculty_wb = openpyxl.load_workbook(FACULTY_SOURCE, data_only=True, read_only=True)
    faculty_ws = faculty_wb["Faculty"]
    faculty_headers = [clean(value) for value in next(faculty_ws.iter_rows(values_only=True))]
    faculty_records = [dict(zip(faculty_headers, row)) for row in faculty_ws.iter_rows(min_row=2, values_only=True)]
    faculty_by_name = {}
    faculty_by_initials = {}
    for record in faculty_records:
        if str(record.get("Active", "Yes")).strip().casefold() not in {"yes", "true", "1", "active"}:
            continue
        faculty_by_name.setdefault(norm(record.get("Faculty Name")), []).append(record)
        faculty_by_initials.setdefault(norm(record.get("Initials")), []).append(record)

    def faculty_display(person):
        linked = f"{person.user.first_name} {person.user.last_name}".strip() if person.user_id else ""
        return linked or person.name or person.initials or ""

    section_candidates = {}
    for db_section in db_sections.values():
        key = norm(db_section.name)
        section_candidates.setdefault(key, []).append(db_section)

    def canonical_section(raw):
        value = clean(raw)
        aliases = [value]
        upper = value.upper()
        for source_prefix, target_prefix in (("CSE(AI)-", "CSAI "), ("CSE(AI)", "CSAI "),
                                              ("CSE(CCML)-", "CCML "), ("CSE(CCML)", "CCML "),
                                              ("CSE(IOTBC)-", "IOTBC "), ("CSE(IOTBC)", "IOTBC "),
                                              ("CSE(AIBC)", "AIBC "), ("CS AI-", "CSAI-")):
            if upper.startswith(source_prefix):
                aliases.append(target_prefix + value[len(source_prefix):].replace("-", " ").strip())
        matches = {str(item.pk): item for alias in aliases for item in section_candidates.get(norm(alias), [])}
        return next(iter(matches.values())) if len(matches) == 1 else None

    selected_sheets = []
    skipped_sheets = []
    for ws in wb.worksheets:
        title = ws.title
        header = clean(ws.cell(1, 1).value)
        section_match = re.search(r"Section\s*:\s*([^\n]+)", str(ws.cell(1, 1).value or ""), re.I)
        if title.casefold().startswith("copy of") or not section_match:
            skipped_sheets.append(title)
            continue
        raw_section = clean(section_match.group(1))
        section_obj = canonical_section(raw_section)
        selected_sheets.append((ws, raw_section, section_obj))

    resolved_sources = []
    for ws, raw_section, section_obj in selected_sheets:
        sheet_name = ws.title
        section = section_obj.name if section_obj else raw_section
        metadata = {}
        header_row = next((row for row in range(1, min(ws.max_row, 20) + 1)
                           if any(clean(ws.cell(row, col).value).casefold() in {"codes", "course code"}
                                  for col in range(1, min(ws.max_column, 15) + 1))), None)
        header_cols = {}
        if header_row:
            for col in range(1, min(ws.max_column, 15) + 1):
                label = clean(ws.cell(header_row, col).value).casefold()
                if label in {"codes", "course code"}:
                    header_cols["code"] = col
                elif label in {"meta data", "metadata"}:
                    header_cols["pattern"] = col
                elif label == "faculty name":
                    header_cols["faculty"] = col
                elif label == "credit":
                    header_cols["credit"] = col
        for row in range((header_row or 13) + 1, ws.max_row + 1):
            if not all(key in header_cols for key in ("code", "pattern", "faculty")):
                break
            code, pattern, faculty = (clean(ws.cell(row, header_cols[key]).value)
                                      for key in ("code", "pattern", "faculty"))
            credit = clean(ws.cell(row, header_cols.get("credit", 2)).value)
            if code and pattern:
                metadata[pattern] = {"code": code, "faculty": faculty, "credit": credit}
        merged = {(area.min_row, area.min_col): area.max_col for area in ws.merged_cells.ranges
                  if area.min_row in {r for _, r in DAYS} and area.max_row == area.min_row}
        for day, row in DAYS:
            col = 3
            while col <= 10:
                value = clean(ws.cell(row, col).value)
                if not value or value in NON_CLASS:
                    col += 1
                    continue
                pattern = next((item for item in sorted(metadata, key=len, reverse=True)
                                if value.startswith(item)), None)
                end_col = merged.get((row, col), col)
                cells = list(range(col, end_col + 1))
                periods = [PERIOD_LABELS[c - 3] if c - 3 < len(PERIOD_LABELS) else "UNKNOWN"
                           for c in cells]
                periods = [period for period in periods if period != "LUNCH"]
                if not pattern:
                    review.append(["UNRESOLVED", sheet_name, ws.cell(row, col).coordinate, section,
                                   day, ", ".join(periods), value, "", "", "",
                                   "Could not match grid code to course metadata; do not import as-is"])
                    col = end_col + 1
                    continue
                info = metadata[pattern]
                raw_room = value[len(pattern):].strip(" /")
                entry_type = "PRACTICAL" if pattern.startswith("P/") else "LECTURE"
                reason = ""
                offerings = list(CourseOffering.objects.filter(
                    section=section_obj, course__code=info["code"], active=True,
                    default_class_type=entry_type,
                ).select_related("course").prefetch_related("faculties__faculty")) if section_obj else []
                pattern_initials = norm(pattern.rsplit("/", 1)[-1])
                faculty_matches = faculty_by_name.get(norm(info["faculty"]), [])
                if not faculty_matches and pattern_initials:
                    faculty_matches = faculty_by_initials.get(pattern_initials, [])
                faculty_candidates = []
                for offering in offerings:
                    for mapping in offering.faculties.all():
                        person = mapping.faculty
                        if person.employee_code and any(
                            str(person.employee_code).strip() == str(record.get("Employee Code", "")).strip()
                            for record in faculty_matches
                        ):
                            faculty_candidates.append(person)
                faculty_candidates = {str(person.pk): person for person in faculty_candidates}
                # Let the unique offering assignment disambiguate repeated initials.
                if len(faculty_candidates) == 1:
                    assigned = next(iter(faculty_candidates.values()))
                    faculty_matches = [record for record in faculty_matches
                                       if str(record.get("Employee Code", "")).strip()
                                       == str(assigned.employee_code or "").strip()]
                canonical_room = canonical_room_code(raw_room)
                room_candidates = [room for room in active_rooms
                                   if canonical_room_code(room.code) == canonical_room] if raw_room else []
                if len(offerings) != 1:
                    reason = f"Expected one active {entry_type} offering, found {len(offerings)}"
                elif len(faculty_matches) != 1 or len(faculty_candidates) != 1:
                    reason = f"Faculty workbook/eligible offering mapping is ambiguous or missing ({len(faculty_matches)} workbook matches; {len(faculty_candidates)} assigned matches)"
                elif not raw_room and section_obj and section_obj.year == 4:
                    offering = offerings[0]
                    person = next(iter(faculty_candidates.values()))
                    import_ws.append([section, info["code"], str(offering.course.credit),
                                      person.employee_code or "", faculty_display(person), day,
                                      periods[0] if periods else "", "ONLINE", entry_type, len(periods) or 1])
                    resolved_sources.append((sheet_name, ws.cell(row, col).coordinate, section,
                                            day, ", ".join(periods), value))
                elif len(room_candidates) != 1:
                    reason = f"Room mapping is ambiguous or missing ({len(room_candidates)} matches)"
                elif "UNKNOWN" in periods or not periods:
                    reason = "Grid span does not map to canonical teaching periods"
                elif len(periods) > 1 and entry_type != "PRACTICAL":
                    reason = "Merged multi-period lecture requires manual confirmation"
                else:
                    offering = offerings[0]
                    person = next(iter(faculty_candidates.values()))
                    room = room_candidates[0]
                    start_label = periods[0]
                    block = len(periods)
                    if any(PERIOD_LABELS.index(periods[i + 1]) != PERIOD_LABELS.index(periods[i]) + 1
                           for i in range(len(periods) - 1)):
                        reason = "Merged cell spans non-consecutive canonical periods"
                    else:
                        import_ws.append([section, info["code"], str(offering.course.credit),
                                          person.employee_code or "", faculty_display(person), day,
                                          start_label, room.code, entry_type, block])
                        resolved_sources.append((sheet_name, ws.cell(row, col).coordinate, section,
                                                day, ", ".join(periods), value))
                if "UNKNOWN" in periods:
                    reason = (reason + "; " if reason else "") + "Grid span exceeds known slot labels"
                review.append(["REVIEW REQUIRED" if reason else "RESOLVED", sheet_name,
                               ws.cell(row, col).coordinate, section, day, ", ".join(periods),
                               value, info["code"], info["faculty"], raw_room,
                               reason or "Resolved from local CourseOffering faculty assignment and Room ID"])
                col = end_col + 1

    # Run the real importer validator against an unsaved in-memory version
    # identity. No timetable row or version is created/modified in the DB.
    from scheduling.services.timetable_import import parse as preview_parse
    import uuid
    preview_version = TimetableVersion(
        id=uuid.uuid4(), timetable=version.timetable, version_no=999,
        created_by=version.created_by,
    )
    import_values = list(import_ws.values)
    import_headers = import_values[0]
    import_rows = [dict(zip(import_headers, values)) for values in import_values[1:]]
    preview_result, _preview_grouped = preview_parse(preview_version, import_rows)
    preview_ws = wb.create_sheet("Import Preview")
    preview_ws.append(["Import Row", "Source Sheet", "Cell", "Section", "Day", "Period(s)",
                       "Issue Code", "Issue", "Official Cell"])
    for issue in preview_result["errors"]:
        source_index = issue.get("row", 0) - 2
        source = resolved_sources[source_index] if 0 <= source_index < len(resolved_sources) else ("", "", "", "", "", "")
        preview_ws.append([issue.get("row"), source[0], source[1], source[2], source[3], source[4],
                           issue.get("code", ", ".join(issue.get("codes", []))), issue.get("message"), source[5]])
    readme.append([f"Read-only empty-draft importer preview: {preview_result['valid']} valid, {preview_result['invalid']} invalid."])
    readme.append(["See Import Preview for exact errors; mapped rows still need correction before import."])

    import_ws.freeze_panes = "A2"
    for sheet in (readme, import_ws, review, offdays, preview_ws):
        sheet.freeze_panes = "A2"
        sheet.auto_filter.ref = sheet.dimensions
        for cell in sheet[1]:
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = PatternFill("solid", fgColor="17365D")
            cell.alignment = Alignment(wrap_text=True, vertical="center")
        for column in sheet.columns:
            letter = get_column_letter(column[0].column)
            width = min(max(max(len(str(c.value or "")) for c in column) + 2, 12), 52)
            sheet.column_dimensions[letter].width = width
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    wb.save(OUTPUT)
    print(f"OUTPUT={OUTPUT}")
    print(f"IMPORT_ROWS={import_ws.max_row - 1}")
    print(f"REVIEW_ITEMS={review.max_row - 1}")
    unresolved = sum(1 for row in review.iter_rows(min_row=2, values_only=True) if row[0] == "REVIEW REQUIRED")
    print(f"UNRESOLVED_ITEMS={unresolved}")
    print(f"SOURCE_SECTION_SHEETS={len(selected_sheets)}")
    print(f"SKIPPED_SHEETS={len(skipped_sheets)}")
    print(f"EMPTY_DRAFT_PREVIEW_VALID={preview_result['valid']}")
    print(f"EMPTY_DRAFT_PREVIEW_INVALID={preview_result['invalid']}")
    print("STATUS=NOT_IMPORT_READY")


if __name__ == "__main__":
    main()
