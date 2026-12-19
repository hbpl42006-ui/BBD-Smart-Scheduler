"""Read each section sheet's sign-off block from the timetable workbook into Section.signatories."""
import re
from collections import Counter

import openpyxl
from django.core.management.base import BaseCommand
from django.db import transaction

from academics.models import CourseOffering, Section


def _key(value):
    value = value.upper().replace('(LE)', '').replace('CSE(AI)', 'CSAI').replace('CS AIBC', 'AIBC')
    value = value.replace('CS AI', 'CSAI').replace('CSE(', '').replace('CS CCML', 'CCML')
    value = value.replace('M.TECH-II', 'MTCSAI2').replace('M.TECH-I', 'MTCSAI1')
    return re.sub(r'[^A-Z0-9]', '', value)


def _role(title):
    lowered = title.lower()
    if 'dean' in lowered:
        return 'dean'
    if 'academic' in lowered:
        return 'academic'
    if 'head' in lowered or 'coordinator' in lowered:
        return 'head'
    return None


def read_signoff(sheet):
    rows = []
    for row in sheet.iter_rows(max_row=60, max_col=14, values_only=True):
        cells = [(column, ' '.join(str(v).split())) for column, v in enumerate(row) if v not in (None, '')]
        if cells:
            rows.append(cells)
    for index in range(len(rows) - 1, 0, -1):
        if any('school of engineering' in text.lower() and 'dean' in text.lower() for _, text in rows[index]):
            names = rows[index - 1]
            result = {}
            for column, title in rows[index]:
                role = _role(title)
                if role:
                    name_column, name = min(names, key=lambda cell: abs(cell[0] - column))
                    if abs(name_column - column) <= 2:
                        result[role] = {'name': name, 'title': title}
            return result
    return {}


def read_labels(sheet):
    """Course code -> subject abbreviation, from the sheet's Codes / Meta Data table."""
    labels, in_table = {}, False
    for row in sheet.iter_rows(max_row=60, max_col=14, values_only=True):
        code = str(row[2] or '').strip() if len(row) > 6 else ''
        if code == 'Codes':
            in_table = True
        elif in_table and code and row[6]:
            parts = str(row[6]).strip().split('/')
            label = (parts[1] if len(parts) > 1 else parts[0]).strip()
            if label:
                labels[code] = label
    if 'NCC4451' in labels:
        labels['NCC4451'] = 'NSSY'
    return labels


class Command(BaseCommand):
    help = 'Import sign-off names and subject abbreviations from the official timetable workbook.'

    def add_arguments(self, parser):
        parser.add_argument('workbook')

    @transaction.atomic
    def handle(self, *args, workbook, **options):
        book = openpyxl.load_workbook(workbook, data_only=True, read_only=True)
        sections = {}
        for section in Section.objects.filter(semester__type='EVEN'):
            sections[_key(section.name.replace('MTCSAI-', 'MTCSAI'))] = section
        found = {}
        for sheet in book.worksheets:
            section = sections.get(_key(sheet.title))
            if section:
                found[section.pk] = (section, read_signoff(sheet))
                for code, label in read_labels(sheet).items():
                    CourseOffering.objects.filter(section=section, course__code=code).update(
                        timetable_label=label[:32])

        # Sheets without an academic coordinator or dean use the workbook's usual one.
        common = {}
        for role in ('academic', 'dean'):
            counts = Counter((s[role]['name'], s[role]['title']) for _, s in found.values() if role in s)
            if counts:
                name, title = counts.most_common(1)[0][0]
                common[role] = {'name': name, 'title': title}

        for section, signoff in found.values():
            missing = [role for role in ('head', 'academic', 'dean') if role not in signoff]
            if missing:
                self.stdout.write(f'{section.name}: sheet has no {", ".join(missing)}')
            section.signatories = {**common, **signoff}
            section.save(update_fields=['signatories', 'updated_at'])

        unmatched = [s.name for s in sections.values() if s.pk not in found]
        self.stdout.write(f'Updated {len(found)} of {len(sections)} sections. Unmatched: {unmatched}')
