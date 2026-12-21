from django.core import mail
from django.test import override_settings
from rest_framework.test import APITestCase

from accounts.models import Role, User
from faculty.models import Faculty
from institutions.models import Department, Institution
from . import services
from .models import Broadcast


@override_settings(BROADCAST_INLINE=True, BROADCAST_MAIL_INTERVAL=0, BROADCAST_TEST_ADDRESS='',
                   BROADCAST_SUBJECT_PREFIX='[BBD Scheduler]', EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend')
class BroadcastTests(APITestCase):
    def setUp(self):
        inst = Institution.objects.create(name='BBD')
        self.cs = Department.objects.create(institution=inst, name='CS', code='CS')
        self.me = Department.objects.create(institution=inst, name='ME', code='ME')
        self.a = Faculty.objects.create(name='Dr. A', email='a@bbdu.ac.in', department=self.cs, employee_code='E1', initials='AB')
        self.b = Faculty.objects.create(name='Dr. B', email='b@bbdu.ac.in', department=self.cs, employee_code='E2', initials='AB')
        self.c = Faculty.objects.create(name='Dr. C', email='', department=self.cs, employee_code='E3')
        self.d = Faculty.objects.create(name='Dr. D', email='mailto:d@bbdu.ac.in', department=self.me, employee_code='E4')
        self.e = Faculty.objects.create(name='Dr. E', email='not-an-email', department=self.me, employee_code='E5')
        Faculty.objects.create(name='Dr. Old', email='old@bbdu.ac.in', department=self.me, active=False)
        self.admin = User.objects.create_user('admin@x.com', 'Pass-word-1', role=Role.ACADEMIC_ADMIN)
        self.client.force_authenticate(self.admin)

    def send(self, **extra):
        return self.client.post('/api/broadcasts/', {'subject': 'Hello', 'body': 'Line one\nLine two', 'confirmed': True, **extra}, format='json')

    def test_preview_counts_and_skipped_without_sending(self):
        data = self.client.post('/api/broadcasts/preview/', {'scope': 'all'}, format='json').json()
        self.assertEqual(data['recipient_count'], 3)
        self.assertEqual({s['name']: s['reason'] for s in data['skipped']},
                         {'Dr. C': 'No email address', 'Dr. E': 'Email address is not valid'})
        self.assertEqual(len(mail.outbox), 0)

    def test_scopes_pick_by_record_not_initials(self):
        dept = self.client.post('/api/broadcasts/preview/', {'scope': 'department', 'department_ids': [str(self.me.id)]}, format='json').json()
        self.assertEqual([r['email'] for r in dept['recipients']], ['d@bbdu.ac.in'])
        one = self.client.post('/api/broadcasts/preview/', {'scope': 'faculty', 'faculty_ids': [str(self.a.id)]}, format='json').json()
        self.assertEqual([r['name'] for r in one['recipients']], ['Dr. A'])  # Dr. B has the same initials

    def test_send_needs_confirmation(self):
        response = self.client.post('/api/broadcasts/', {'subject': 'Hi', 'body': 'x'}, format='json')
        self.assertEqual(response.status_code, 400)
        self.assertEqual(Broadcast.objects.count(), 0)
        self.assertEqual(len(mail.outbox), 0)

    def test_send_one_mail_each_with_prefix_and_no_bcc(self):
        response = self.send()
        self.assertEqual(response.status_code, 201)
        self.assertEqual(sorted(m.to[0] for m in mail.outbox), ['a@bbdu.ac.in', 'b@bbdu.ac.in', 'd@bbdu.ac.in'])
        self.assertTrue(all(len(m.to) == 1 and not m.bcc and m.subject == '[BBD Scheduler] Hello' for m in mail.outbox))
        item = Broadcast.objects.get()
        self.assertEqual((item.status, item.sent_count, item.failed_count, item.total_count), ('done', 3, 0, 3))
        detail = self.client.get(f'/api/broadcasts/{item.id}/').json()
        self.assertEqual({r['status'] for r in detail['recipients']}, {'sent'})
        self.assertEqual(len(detail['skipped']), 2)

    def test_partial_failure_then_retry_failed(self):
        real = services._message
        def flaky(broadcast, recipient):
            message = real(broadcast, recipient)
            if recipient.email == 'b@bbdu.ac.in' and flaky.fail:
                message.connection = type('Boom', (), {'send_messages': lambda self, m: (_ for _ in ()).throw(OSError('SMTP down')),
                                                       'open': lambda self: False, 'close': lambda self: None})()
            return message
        flaky.fail = True
        services._message = flaky
        try:
            item_id = self.send().json()['id']
            item = Broadcast.objects.get(pk=item_id)
            self.assertEqual((item.status, item.sent_count, item.failed_count), ('done', 2, 1))
            bad = item.recipients.get(status='failed')
            self.assertEqual(bad.email, 'b@bbdu.ac.in')
            self.assertIn('SMTP down', bad.error)
            flaky.fail = False
            sent_before = len(mail.outbox)
            self.assertEqual(self.client.post(f'/api/broadcasts/{item_id}/retry-failed/').status_code, 200)
            item.refresh_from_db()
            self.assertEqual((item.sent_count, item.failed_count), (3, 0))
            self.assertEqual(len(mail.outbox) - sent_before, 1)  # only the failed one was sent again
            self.assertEqual(self.client.post(f'/api/broadcasts/{item_id}/retry-failed/').status_code, 400)
        finally:
            services._message = real

    @override_settings(BROADCAST_TEST_ADDRESS='dev@example.com')
    def test_test_address_keeps_real_faculty_safe(self):
        self.send()
        self.assertTrue(mail.outbox)
        self.assertTrue(all(m.to == ['dev@example.com'] and m.subject.startswith('[TEST for ') for m in mail.outbox))

    def test_only_admins(self):
        for role in (Role.FACULTY, Role.TIMETABLE_COORDINATOR, Role.READ_ONLY_VIEWER):
            self.client.force_authenticate(User.objects.create_user(f'{role}@x.com', 'Pass-word-1', role=role))
            self.assertEqual(self.client.post('/api/broadcasts/preview/', {}, format='json').status_code, 403)
            self.assertEqual(self.send().status_code, 403)
            self.assertEqual(self.client.get('/api/broadcasts/').status_code, 403)
        self.client.force_authenticate(None)
        self.assertEqual(self.client.get('/api/broadcasts/').status_code, 401)
        self.assertEqual(len(mail.outbox), 0)
