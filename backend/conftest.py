import pytest


@pytest.fixture(autouse=True)
def mail_is_never_redirected_or_slow_in_tests(settings):
    """A developer's .env may set a test recipient or slow sending; tests must not depend on it."""
    settings.EMAIL_TEST_RECIPIENT = ''
    settings.TIMETABLE_MAIL_INLINE = True
    settings.PUSH_INLINE = True
    settings.FIREBASE_CREDENTIALS_FILE = ''
    settings.PUSH_TEST_USER_EMAIL = ''
    settings.TIMETABLE_MAIL_RETRY_DELAY = 0
