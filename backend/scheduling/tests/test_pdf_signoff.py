"""Footer signatures, fonts and grid text of the printed timetables."""
import re

import pytest
from django.test import override_settings

from academics.models import Section
from faculty.models import Faculty
from scheduling import faculty_book, signoff, timetable_book
from scheduling.models import ScheduleEntry, TimetableVersion
from scheduling.tests.test_temporary_schedules import temporary_data  # noqa: F401
from scheduling.tests.test_timetable_book_versions import two_versions, text, SECTION_URL, FACULTY_URL  # noqa: F401


def set_head(section, title, name='Someone Else'):
    section.signatories = {'head': {'name': name, 'title': title}, 'academic': {'name': 'Dr. V K Maurya', 'title': 'Coordinator-Academic Activities'}}
    section.save()


@pytest.mark.django_db
def test_section_footer_has_head_and_dean_only(two_versions):
    d = two_versions
    set_head(d['section'], 'Group Coordinator B.Tech (CSE)')
    d['client'].get(SECTION_URL)
    shown = text(d)
    assert 'Head-B.Tech' in shown and 'Dean \\(School of Engineering\\)' in shown and 'Praveen Kumar Shukla' in shown
    assert 'Academic Activities' not in shown and 'Group Coordinator' not in shown and 'V K Maurya' not in shown
    assert 'Someone Else' not in shown  # the Head's name comes from the settings


@pytest.mark.django_db
def test_sheet_title_is_kept_when_it_is_a_head_title(two_versions):
    d = two_versions
    set_head(d['section'], 'Head-B. Tech (CSE-AIBC-2A)')
    assert signoff.section_signoff(d['section'])['head']['title'] == 'Head-B.Tech (CSE-AIBC-2A)'
    set_head(d['section'], '')
    assert signoff.section_signoff(d['section'])['head']['title'].startswith('Head-B.Tech')


@pytest.mark.django_db
@override_settings(TIMETABLE_SIGNOFF={'heads': {'CSE': {'name': 'Dr. New Head', 'title': 'Head-B.Tech (CSE)'},
                                                'CSE-AI': {'name': 'Dr. Other Head', 'title': 'Head-B.Tech (CSE-AI)'}},
                                      'dean': {'name': 'Dean Name', 'title': 'Dean (School of Engineering)'}})
def test_names_are_edited_in_settings(two_versions):
    d = two_versions
    d['section'].name = 'CS 2A'
    d['section'].save()
    d['client'].get(SECTION_URL)
    shown = text(d)
    assert 'Dr. New Head' in shown and 'Dean Name' in shown and 'Praveen' not in shown


def test_family_of_section_names():
    class P:  # a stand in with just what family() reads
        def __init__(self, name, code='BTECH-CSE'):
            self.name, self.program = name, type('Pr', (), {'code': code})
    for name in ('CS-1C', 'CS 2A', 'CSE-3A', 'CS 2F (LE)'):
        assert signoff.family(P(name)) == 'CSE', name
    for name in ('CSAI-1C', 'CSAI 4D', 'CSE(AI)-3H', 'AIBC-2A', 'CCML 3A', 'IOT 4A'):
        assert signoff.family(P(name)) == 'CSE-AI', name


@pytest.mark.django_db
def test_faculty_page_footer_and_no_external_trainer(two_versions):
    d = two_versions
    d['client'].get(FACULTY_URL)
    shown = text(d)
    assert 'Head-B.Tech' in shown and 'Dean \\(School of Engineering\\)' in shown
    assert 'Academic Activities' not in shown and 'Group Coordinator' not in shown
    ScheduleEntry.objects.filter(version__status='DRAFT').update(external_trainer='IBM Industry Trainer')
    d['client'].get(FACULTY_URL, {'source': 'draft'})
    assert 'IBM' not in text(d)  # an external trainer is on no faculty page


@pytest.mark.django_db
def test_faculty_with_both_programs_gets_both_heads(two_versions):
    d = two_versions
    other = Section.objects.get(pk=d['section'].pk)
    other.pk = None
    other.name = 'CSAI 2A'
    other.save()
    ScheduleEntry.objects.filter(version=d['version']).update(section=other)
    d['client'].get(FACULTY_URL)
    shown = text(d)
    assert 'Head-B.Tech \\(CSE-AI\\)' in shown


@pytest.mark.django_db
def test_one_font_family_in_every_pdf(two_versions):
    d = two_versions
    for url in (SECTION_URL, FACULTY_URL):
        d['pages'].clear()
        content = d['client'].get(url).content
        fonts = set(re.findall(rb'/BaseFont /([A-Za-z-]+)', content))
        assert fonts == {b'Times-Roman', b'Times-Bold'}


def test_long_grid_label_wraps_instead_of_shrinking():
    canvas = timetable_book._Canvas()
    width = 84
    canvas.cell_text(0, 0, width, 31, ['L/QPAFM/SSI/512/Lab'])  # too wide in one line at 11 pt
    sizes = {float(m) for m in re.findall(r'/F1 ([0-9.]+) Tf', ' '.join(canvas.commands))}
    assert sizes == {timetable_book.GRID_SIZE}
    assert len(canvas.commands) == 2 + 0 or sum('Tj' in c for c in canvas.commands) == 2


def test_grid_text_is_bigger_than_course_table_text():
    assert timetable_book.GRID_SIZE > timetable_book.TABLE_SIZE
