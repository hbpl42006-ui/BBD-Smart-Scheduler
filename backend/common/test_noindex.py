import pytest
from rest_framework.test import APIClient

from accounts.models import Role, User


@pytest.mark.django_db
def test_api_and_pdf_responses_are_noindex():
    client = APIClient()
    assert client.get('/api/health/')['X-Robots-Tag'] == 'noindex, nofollow'
    assert client.get('/api/section-timetables/all-pdf/')['X-Robots-Tag'] == 'noindex, nofollow'  # even an error response
    client.force_authenticate(User.objects.create_user('seo-admin@test.local', 'pass', role=Role.SUPER_ADMIN))
    response = client.get('/api/section-timetables/all-pdf/')
    assert response['X-Robots-Tag'] == 'noindex, nofollow'
