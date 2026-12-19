from pathlib import Path

import django
import openpyxl
import sys


ROOT = Path(r"F:\BBD Smart Scheduler")
BACKEND = ROOT / "backend"
OFFICIAL = Path(r"F:\BBD Time scheduler data\original data bbd\Odd Sem TT Session (2026-27)  (1).xlsx")
PROPOSED = ROOT / "artifacts" / "BBDU_Timetable_24_Corrected_Weekly_Off_Draft.xlsx"
OUTPUT = ROOT / "artifacts" / "BBDU_Timetable_24_Practical_Block_Review.xlsx"
VERSION_ID = "e5ba666e-b867-4d08-8960-7ede38c98222"

TARGETS = [
    ("CSAI-1G", "RBS5152", "CS AI-1G"),
    ("CS 2F (LE)", "NCS4353", "CS2F"),
    ("CS 3B", "NCS4553", "CS3B"),
    ("CS 3C", "NCS4553", "CS3C"),
    ("CS 3G", "NCS4554", "CS3G"),
    ("CSAI 3A", "NAI4554", "CSE(AI)3A"),
    ("CSAI 3C", "NAI4552", "CSE(AI)3C"),
    ("CS 4G", "NCS4751", "CS-4G"),
    ("CS 4K", "NCS4751", "CS4K"),
]
ERROR_ROWS = [353, 580, 881, 891, 893, 894, 897, 909, 990, 996, 997, 1034, 1045, 1099, 1100, 1415, 1416, 1497, 1498]


def val(row, header_map, name):
    return row[header_map[name] - 1]


def main():
    import os
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    os.chdir(BACKEND)
    sys.path.insert(0, str(BACKEND))
    django.setup()
    from scheduling.models import TimetableVersion

    version = TimetableVersion.objects.get(pk=VERSION_ID)
    official_wb = openpyxl.load_workbook(OFFICIAL, data_only=True)
    proposed_wb = openpyxl.load_workbook(PROPOSED)
    proposed_ws = proposed_wb["Timetable Import"]
    header_map = {c.value: c.column for c in proposed_ws[1]}
    rows_by_target = {}
    for section, code, _sheet_name in TARGETS:
        rows_by_target[(section, code)] = []
    for row_no in range(2, proposed_ws.max_row + 1):
        key = (str(proposed_ws.cell(row_no, header_map["Section"]).value).strip(),
               str(proposed_ws.cell(row_no, header_map["Course Code"]).value).strip())
        if key in rows_by_target:
            rows_by_target[key].append((row_no, [proposed_ws.cell(row_no, c).value for c in range(1, proposed_ws.max_column + 1)]))

    # Exact legacy timetable abbreviations differ from course codes; include all
    # practical placements on each sheet and identify matching rows by course metadata.
    def sessions_for(sheet_name, course_code):
        ws = official_wb[sheet_name]
        metadata = None
        for r in range(13, 31):
            if str(ws.cell(r, 3).value or "").strip().upper() == course_code.upper():
                metadata = str(ws.cell(r, 7).value or "").strip()
                break
        if not metadata:
            return [], ""
        sessions = []
        merged = list(ws.merged_cells.ranges)
        for r in range(7, 12):
            day = str(ws.cell(r, 2).value or "").strip()
            for c in range(3, 11):
                text = str(ws.cell(r, c).value or "").strip()
                if not text.startswith("P/") or not _metadata_match(text, metadata):
                    continue
                span_range = next((item for item in merged if ws.cell(r, c).coordinate in item), None)
                span = span_range.max_col - span_range.min_col + 1 if span_range and span_range.min_row == span_range.max_row else 1
                sessions.append((day, str(ws.cell(6, c).value or "").replace("\n", " ").strip(), span, text))
        faculty = ""
        for r in range(13, 31):
            if str(ws.cell(r, 3).value or "").strip().upper() == course_code.upper():
                faculty = str(ws.cell(r, 9).value or "").strip()
                break
        return sessions, f"{metadata} / {faculty}"

    summary = proposed_wb.create_sheet("Practical Review Summary")
    summary.append(["Section", "Course", "Configured weekly periods", "Required block size", "Remainder allowed", "Offering type", "Official practical slots (merged span = hours)", "Current proposed rows / periods", "Preview invalid rows", "Review finding / decision needed"])
    details = proposed_wb.create_sheet("Practical Review Details")
    details.append(["Section", "Course", "Proposed Excel row", "Day", "Time Slot", "Room", "Faculty", "Official slot evidence", "Configured rule", "Review note"])

    for section, course, sheet_name in TARGETS:
        offering = version.timetable.semester.course_offerings.filter(section__name=section, course__code=course, active=True).first()
        if not offering:
            offering = version.timetable.semester.course_offerings.filter(section__name__iexact=section, course__code__iexact=course, active=True).first()
        sessions, metadata = sessions_for(sheet_name, course)
        placements = rows_by_target[(section, course)]
        bad = [row_no for row_no, _ in placements if row_no in ERROR_ROWS]
        req = f"{offering.weekly_periods} periods / block {offering.required_block_size}; remainder={'yes' if offering.allow_remainder_period else 'no'}" if offering else "NO ACTIVE OFFERING FOUND"
        official_text = "; ".join(f"{d} {t} (span {span}) {code}" for d, t, span, code in sessions) or "No matching official practical cell found"
        if section == "CS 3C" and course == "NCS4553":
            note = "Official sheet shows a mix of single and merged practical cells; one offering has no batch/session identity. Confirm whether separate cells are distinct batches and reconcile required weekly periods."
        elif len(bad) and len(placements) != (offering.weekly_periods if offering else len(placements)):
            note = "Imported period count differs from configured weekly periods; identify extra/missing allocation before changing block placement."
        elif any(span == 1 for _d, _t, span, _code in sessions) and offering and offering.required_block_size > 1:
            note = "Official sheet includes a one-period practical while the offering requires a larger block; academic owner must confirm intended block rule."
        elif bad:
            note = "Rows need to be grouped into the official consecutive block, subject to room/faculty availability and clashes."
        else:
            note = "Review source allocation and offering configuration."
        summary.append([section, course, offering.weekly_periods if offering else "", offering.required_block_size if offering else "", offering.allow_remainder_period if offering else "", offering.default_class_type if offering else "", official_text, f"{len(placements)} rows", ", ".join(map(str, bad)), note])
        rule = req + (f"; type={offering.default_class_type}" if offering else "")
        for row_no, row in placements:
            current = f"{val(row, header_map, 'Day')} {val(row, header_map, 'Time Slot')} / room {val(row, header_map, 'Room No.')} / employee {val(row, header_map, 'Employee Code')}"
            details.append([section, course, row_no, val(row, header_map, "Day"), val(row, header_map, "Time Slot"), val(row, header_map, "Room No."), val(row, header_map, "Faculty Name"), official_text, rule, "PREVIEW INVALID" if row_no in ERROR_ROWS else "Check against official allocation"])

    readme = proposed_wb.create_sheet("Read Me - Practical Review", 0)
    readme.append(["PRACTICAL BLOCK REVIEW — NOT IMPORT READY"])
    readme.append(["Base schedule: corrected weekly-off draft; 1,692 timetable rows."])
    readme.append(["Preview: 1,673 valid, 19 invalid; all 19 invalid rows are PRACTICAL_BLOCK_INCOMPLETE."])
    readme.append(["This workbook documents the nine affected offerings, current rows, official workbook blocks, and rule mismatches. It is for academic review; it does not claim to correct the practical errors."])
    readme.append(["Do not import or publish until each decision in Practical Review Summary is resolved and a fresh preview reports zero invalid rows."])

    for ws in (summary, details, readme):
        ws.freeze_panes = "A2"
        ws.auto_filter.ref = ws.dimensions if ws.title != readme.title else "A1:A5"
        for column in ws.columns:
            letter = column[0].column_letter
            max_length = max((len(str(cell.value or "")) for cell in column), default=10)
            ws.column_dimensions[letter].width = min(max(max_length + 2, 14), 65)
        for row in ws.iter_rows():
            for cell in row:
                cell.alignment = openpyxl.styles.Alignment(vertical="top", wrap_text=True)
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    proposed_wb.save(OUTPUT)
    print(f"OUTPUT={OUTPUT}")
    print(f"OFFERINGS={len(TARGETS)}")
    print(f"ERROR_ROWS={len(ERROR_ROWS)}")
    print(f"SOURCE_ROWS={proposed_ws.max_row - 1}")


def _metadata_match(cell_text, metadata):
    # Token abbreviations in the timetable use the same slash-separated metadata.
    tokens = [part.strip().upper() for part in metadata.split("/") if part.strip()]
    text = cell_text.upper().replace(" ", "")
    return bool(tokens) and all(token.replace(" ", "") in text for token in tokens[-2:])


if __name__ == "__main__":
    main()
