"""Faculty timetable page (same data as the PDF), faculty own-access rules, and 12 hour times."""
import datetime as dt
import re
import zlib

import pytest
from rest_framework.test import APIClient

from accounts.models import Role, User
from common.timefmt import fmt_range, fmt_time, localize, short_range
from faculty.models import Faculty
from scheduling.tests.test_temporary_schedules import temporary_data  # noqa: F401
from scheduling.tests.test_timetable_mail import mail_data  # noqa: F401


def t(h, m=0):
    return dt.time(h, m)


def pdf_text(content):
    drawn = b' '.join(zlib.decompress(m) for m in re.findall(rb'stream\n(.*?)\nendstream', content, re.S))
    return drawn.decode('cp1252')


@pytest.fixture
def live(mail_data):
    v = mail_data['version']
    v.status = 'PUBLISHED'
    v.save()
    return mail_data


def client_for(user):
    c = APIClient()
    c.force_authenticate(user)
    return c


def faculty_user(person, name='fac'):
    user = User.objects.create_user(email=f'{name}@bbdu.test', password='x-Test-12345', role=Role.FACULTY)
    person.user = user
    person.save()
    return user


def test_formatter_outputs():
    assert [fmt_time(t(h)) for h in (9, 12, 13, 14, 16, 17)] == ['9:00 AM', '12:00 PM', '1:00 PM', '2:00 PM', '4:00 PM', '5:00 PM']
    assert fmt_range(t(13), t(14)) == '1:00 PM - 2:00 PM'
    assert [short_range(t(a), t(a + 1)) for a in (9, 10, 12, 13)] == ['09 to 10', '10 to 11', '12 to 1', '1 to 2']
    assert localize('Class at 16:00 and 09:30') == 'Class at 4:00 PM and 9:30 AM'


@pytest.mark.django_db
def test_faculty_sees_own_timetable_only(live):
    own, other = live['faculty'], live['two']
    c = client_for(faculty_user(own))
    ok = c.get('/api/faculty-timetable-page/me/')
    assert ok.status_code == 200 and ok.json()['page']['faculty']['id'] == str(own.pk) if 'page' in ok.json() else ok.status_code == 200
    assert c.get(f'/api/faculty-timetable-page/{other.pk}/').status_code == 403
    assert c.get(f'/api/faculty-timetable-page/{other.pk}/pdf/').status_code == 403
    assert c.get('/api/faculty-timetable-page/me/?source=draft').status_code == 403


@pytest.mark.django_db
def test_unlinked_faculty_account_gets_clear_code(live):
    user = User.objects.create_user(email='nolink@bbdu.test', password='x-Test-12345', role=Role.FACULTY)
    r = client_for(user).get('/api/faculty-timetable-page/me/')
    assert r.status_code == 404 and r.json()['code'] == 'FACULTY_PROFILE_NOT_LINKED'


@pytest.mark.django_db
def test_page_data_matches_pdf(live):
    own = live['faculty']
    c = client_for(faculty_user(own))
    page = c.get('/api/faculty-timetable-page/me/').json()
    model = page.get('page', page)
    pdf = c.get('/api/faculty-timetable-page/me/pdf/')
    assert pdf.status_code == 200 and pdf.content.startswith(b'%PDF')
    text = pdf_text(pdf.content)
    assert own.name in text
    for item in (i for row in model['rows'] for cell in row['cells'] for i in cell['items']):
        assert item['subject'][:20] in text or item['section'] in text
    assert '13:00' not in text and '16:00' not in text and '14:00' not in text


def test_signoff_sits_under_the_table_and_above_the_page_edge():
    from scheduling.timetable_book import SIGNOFF_GAP, SIGNOFF_MIN_NAME_Y, _Canvas, draw_signoff

    def name_y(table_end):
        canvas = _Canvas()
        draw_signoff(canvas, 28, 800, [{'name': 'Head Name', 'title': 'Head-B.Tech'}], {'name': 'Dean Name', 'title': 'Dean'}, table_end=table_end)
        return canvas.commands

    short, long_ = '\n'.join(map(str, name_y(400))), '\n'.join(map(str, name_y(120)))
    assert f'{400 - SIGNOFF_GAP:g}' in short       # short table: block follows the table
    assert f'{SIGNOFF_MIN_NAME_Y:g}' in long_      # long table: never lower than 25 mm from the edge


def test_long_subject_table_moves_signatures_together_to_next_page(live):
    from scheduling import faculty_book
    from scheduling.models import Section

    info = {}
    faculty_book.build_faculty_book(Section.objects.all(), include_empty=True, version=live['version'], info=info, only=[live['faculty'].pk])
    model = dict(info['models'][live['faculty'].pk])
    row = {'code': 'X1', 'name': 'Extra course', 'kind': 'Theory', 'hours': 1, 'sections': 'A'}
    model['subjects'] = [dict(row, code=f'X{i}') for i in range(25)]
    extra = []
    first = faculty_book._draw_page(model, extra)
    text = lambda cmds: ' '.join(map(str, cmds))
    assert len(extra) == 1
    assert 'Dean' not in text(first) and 'Dean' in text(extra[0])
    model['subjects'] = model['subjects'][:2]
    extra = []
    assert 'Dean' in text(faculty_book._draw_page(model, extra)) and extra == []


@pytest.mark.django_db
def test_page_response_carries_the_publish_date(live):
    from django.utils import timezone
    v = live['version']
    v.published_at = timezone.now()
    v.save()
    data = client_for(faculty_user(live['faculty'], 'pub')).get('/api/faculty-timetable-page/me/').json()
    assert data['version']['published_at'].startswith(str(timezone.now().year))
