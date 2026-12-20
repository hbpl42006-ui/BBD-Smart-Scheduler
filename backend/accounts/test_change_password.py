from rest_framework.test import APITestCase
from accounts.models import User


class ChangePasswordTests(APITestCase):
    def setUp(self):
        self.user = User.objects.create_user('f@example.com', 'Temp@pass123', must_change_password=True)
        data = self.client.post('/api/auth/login/', {'email': 'f@example.com', 'password': 'Temp@pass123'}).json()
        self.assertTrue(data['user']['must_change_password'])
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {data['access']}")

    def change(self, current, new):
        return self.client.post('/api/auth/change-password/', {'current_password': current, 'new_password': new})

    def test_other_apis_blocked_until_changed(self):
        blocked = self.client.get('/api/dashboard/summary/')
        self.assertEqual(blocked.status_code, 403)
        self.assertEqual(blocked.json()['code'], 'password_change_required')
        self.assertEqual(self.client.get('/api/auth/me/').status_code, 200)
        response = self.change('Temp@pass123', 'Green-river-42')
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.json()['must_change_password'])
        self.assertEqual(self.client.get('/api/dashboard/summary/').status_code, 200)

    def test_bad_requests_keep_old_password(self):
        for current, new in (('wrong', 'Green-river-42'), ('Temp@pass123', 'Temp@pass123'), ('Temp@pass123', '123')):
            self.assertEqual(self.change(current, new).status_code, 400)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password('Temp@pass123'))
        self.assertTrue(self.user.must_change_password)
