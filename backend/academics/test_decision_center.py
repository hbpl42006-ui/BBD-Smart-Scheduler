import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.test import TestCase
from rest_framework.test import APIClient

from accounts.models import Role, User
from academics.models import AcademicSession, Semester
from institutions.models import Department, Institution
from scheduling.models import Timetable, TimetableVersion


class DecisionCenterApiTests(TestCase):
    def setUp(self):
        institution = Institution.objects.create(name='Decision Test University', code='DCT')
        department = Department.objects.create(institution=institution, name='CSE', code='CSE')
        session = AcademicSession.objects.create(institution=institution, name='2026-27',
            start_date='2026-01-01', end_date='2026-12-31')
        semester = Semester.objects.create(session=session, name='Odd Semester', number=1,
            type='ODD', start_date='2026-01-01', end_date='2026-12-31')
        self.user = User.objects.create_user('decision-reader@test.invalid', 'unused', role=Role.ACADEMIC_ADMIN)
        timetable = Timetable.objects.create(institution=institution, academic_session=session,
            semester=semester, department=department, title='Audit', created_by=self.user)
        self.version = TimetableVersion.objects.create(timetable=timetable, version_no=5,
            status=TimetableVersion.Status.DRAFT, created_by=self.user)
        self.client = APIClient()

    def url(self, tab):
        return f'/api/versions/{self.version.pk}/academic-decision-center/{tab}/'

    def test_authentication_required(self):
        self.assertIn(self.client.get(self.url('lib')).status_code, (401, 403))

    def test_non_admin_cannot_read_decision_evidence(self):
        coordinator = User.objects.create_user('decision-coordinator@test.invalid', 'unused',
            role=Role.TIMETABLE_COORDINATOR)
        self.client.force_authenticate(coordinator)
        response = self.client.get(self.url('lib'))
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json()['code'], 'ACADEMIC_ADMIN_REQUIRED')

    def test_version_mismatch_does_not_expose_other_audit(self):
        self.client.force_authenticate(self.user)
        with TemporaryDirectory() as directory:
            file = Path(directory) / 'audit.json'
            file.write_text(json.dumps({'version_id': 'not-this-version'}), encoding='utf-8')
            with patch('academics.decision_center_views.REPORT', file):
                response = self.client.get(self.url('lib'))
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json()['code'], 'AUDIT_VERSION_MISMATCH')

    def test_lib_pagination_filtering_and_stale_evidence(self):
        self.client.force_authenticate(self.user)
        with TemporaryDirectory() as directory:
            file = Path(directory) / 'audit.json'
            file.write_text(json.dumps({'version_id': str(self.version.pk), 'workbook_sha256': 'a'*64,
                'version_fingerprint': 'b'*64,
                'lib_overlap': {'conflicting_entries': [
                    {'entry_id': 'one', 'section': 'CS 3A', 'course': 'NCS1'},
                    {'entry_id': 'two', 'section': 'CS 3B', 'course': 'NCS2'},
                    {'entry_id': 'three', 'section': 'CS 3A', 'course': 'NCS3'}]}}), encoding='utf-8')
            with patch('academics.decision_center_views.REPORT', file):
                with patch('academics.decision_center_views.report_freshness', return_value=[]):
                    first = self.client.get(self.url('lib') + '?section=CS%203A&page_size=1&page=1')
                    second = self.client.get(self.url('lib') + '?section=CS%203A&page_size=1&page=2')
                with patch('academics.decision_center_views.report_freshness', return_value=['source changed']):
                    stale = self.client.get(self.url('lib'))
        self.assertEqual(first.status_code, 200)
        self.assertEqual(first.json()['count'], 2)
        self.assertEqual(first.json()['results'][0]['entry_id'], 'one')
        self.assertTrue(first.json()['has_next'])
        self.assertEqual(second.json()['results'][0]['entry_id'], 'three')
        self.assertEqual(stale.status_code, 409)
        self.assertEqual(stale.json()['code'], 'STALE_EVIDENCE')
