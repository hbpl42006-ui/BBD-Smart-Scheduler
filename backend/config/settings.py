import os
from pathlib import Path
from datetime import timedelta
from urllib.parse import urlparse
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

SECRET_KEY = os.environ.get('DJANGO_SECRET_KEY', 'django-insecure-default-key-for-dev')

DEBUG = os.environ.get('DJANGO_DEBUG', 'True') == 'True'

ALLOWED_HOSTS = [h.strip() for h in os.environ.get('ALLOWED_HOSTS', 'localhost,127.0.0.1,testserver').split(',') if h.strip()]

INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    
    # Third party apps
    'rest_framework',
    'rest_framework_simplejwt',
    'django_filters',
    'corsheaders',
    'drf_spectacular',

    # Local apps
    'accounts',
    'institutions',
    'academics',
    'faculty',
    'rooms',
    'scheduling',
    'approvals',
    'notifications',
    'broadcasts',
    'push',
    'reports',
    'audit',
    'common',
]

MIDDLEWARE = [
    'corsheaders.middleware.CorsMiddleware',
    'django.middleware.security.SecurityMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
    'common.middleware.NoIndexMiddleware',
]

ROOT_URLCONF = 'config.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.debug',
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
            ],
        },
    },
]

WSGI_APPLICATION = 'config.wsgi.application'

DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.sqlite3',
        'NAME': BASE_DIR / 'db.sqlite3',
    }
}
if os.environ.get('DATABASE_URL'):
    parsed_db = urlparse(os.environ['DATABASE_URL'])
    if parsed_db.scheme.startswith('postgres'):
        DATABASES['default'] = {'ENGINE':'django.db.backends.postgresql','NAME':parsed_db.path.lstrip('/'),'USER':parsed_db.username or '','PASSWORD':parsed_db.password or '','HOST':parsed_db.hostname or '','PORT':str(parsed_db.port or 5432)}

AUTH_PASSWORD_VALIDATORS = [
    {
        'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator',
    },
]

LANGUAGE_CODE = 'en-us'
TIME_ZONE = 'UTC'
ACADEMIC_TIME_ZONE = 'Asia/Kolkata'
USE_I18N = True
USE_TZ = True

STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"

MEDIA_URL = "/media/"
MEDIA_ROOT = BASE_DIR / "media"
DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

AUTH_USER_MODEL = 'accounts.User'

REST_FRAMEWORK = {
    'DEFAULT_SCHEMA_CLASS': 'drf_spectacular.openapi.AutoSchema',
    'DEFAULT_AUTHENTICATION_CLASSES': (
        'accounts.authentication.PasswordChangeJWTAuthentication',
    ),
    'DEFAULT_PERMISSION_CLASSES': (
        'rest_framework.permissions.IsAuthenticated',
    ),
    'DEFAULT_FILTER_BACKENDS': ['django_filters.rest_framework.DjangoFilterBackend'],
    'DEFAULT_PAGINATION_CLASS': 'rest_framework.pagination.PageNumberPagination',
    'PAGE_SIZE': 10,
}
SPECTACULAR_SETTINGS = {'TITLE': 'BBD Smart Scheduler API', 'VERSION': '1.0.0', 'SERVE_INCLUDE_SCHEMA': False}

SIMPLE_JWT = {
    'ACCESS_TOKEN_LIFETIME': timedelta(days=1),
    'REFRESH_TOKEN_LIFETIME': timedelta(days=7),
    'ROTATE_REFRESH_TOKENS': True,
    'BLACKLIST_AFTER_ROTATION': True,
    'AUTH_HEADER_TYPES': ('Bearer',),
}

CORS_ALLOWED_ORIGINS = [o.strip() for o in os.environ.get('CORS_ALLOWED_ORIGINS', 'http://localhost:3000,http://127.0.0.1:3000').split(',') if o.strip()]
CORS_ALLOW_CREDENTIALS = True
CORS_EXPOSE_HEADERS = ['Content-Disposition']  # the PDF buttons read the file name (with the version) from it
CSRF_TRUSTED_ORIGINS = [o.strip() for o in os.environ.get('CSRF_TRUSTED_ORIGINS', '').split(',') if o.strip()]
EMAIL_BACKEND = os.environ.get('EMAIL_BACKEND', 'django.core.mail.backends.smtp.EmailBackend')
EMAIL_HOST = os.environ.get('EMAIL_HOST', '')
EMAIL_PORT = int(os.environ.get('EMAIL_PORT', '587'))
EMAIL_HOST_USER = os.environ.get('EMAIL_HOST_USER', '')
EMAIL_HOST_PASSWORD = os.environ.get('EMAIL_HOST_PASSWORD', '')
EMAIL_USE_TLS = os.environ.get('EMAIL_USE_TLS', 'True') == 'True'
DEFAULT_FROM_EMAIL = os.environ.get('DEFAULT_FROM_EMAIL', 'BBD Smart Scheduler <no-reply@localhost>')
EMAIL_REPLY_TO = os.environ.get('EMAIL_REPLY_TO', '').strip()
FRONTEND_URL = os.environ.get('FRONTEND_URL', 'http://localhost:3000')
WHATSAPP_ENABLED = os.environ.get('WHATSAPP_ENABLED', 'false').lower() == 'true'
WHATSAPP_ACCESS_TOKEN = os.environ.get('WHATSAPP_ACCESS_TOKEN', '')
WHATSAPP_PHONE_NUMBER_ID = os.environ.get('WHATSAPP_PHONE_NUMBER_ID', '')
WHATSAPP_BUSINESS_ACCOUNT_ID = os.environ.get('WHATSAPP_BUSINESS_ACCOUNT_ID', '')
WHATSAPP_GRAPH_API_VERSION = os.environ.get('WHATSAPP_GRAPH_API_VERSION', 'v20.0')
WHATSAPP_DEFAULT_LANGUAGE = os.environ.get('WHATSAPP_DEFAULT_LANGUAGE', 'en')
WHATSAPP_TEMPLATE_TIMETABLE_PUBLISHED = os.environ.get('WHATSAPP_TEMPLATE_TIMETABLE_PUBLISHED', '')
WHATSAPP_TEMPLATE_TIMETABLE_UPDATED = os.environ.get('WHATSAPP_TEMPLATE_TIMETABLE_UPDATED', '')
WHATSAPP_TEMPLATE_TIMETABLE_APPROVED = os.environ.get('WHATSAPP_TEMPLATE_TIMETABLE_APPROVED', '')
WHATSAPP_TEMPLATE_TIMETABLE_REJECTED = os.environ.get('WHATSAPP_TEMPLATE_TIMETABLE_REJECTED', '')
WHATSAPP_TEMPLATE_TIMETABLE_REVIEW = os.environ.get('WHATSAPP_TEMPLATE_TIMETABLE_REVIEW', '')
WHATSAPP_WEBHOOK_VERIFY_TOKEN = os.environ.get('WHATSAPP_WEBHOOK_VERIFY_TOKEN', '')
WHATSAPP_APP_SECRET = os.environ.get('WHATSAPP_APP_SECRET', '')

SECURE_SSL_REDIRECT = os.environ.get('DJANGO_SECURE_SSL_REDIRECT', 'False').lower() == 'true'
SESSION_COOKIE_SECURE = os.environ.get('DJANGO_SESSION_COOKIE_SECURE', 'False').lower() == 'true'
CSRF_COOKIE_SECURE = os.environ.get('DJANGO_CSRF_COOKIE_SECURE', 'False').lower() == 'true'
SECURE_HSTS_SECONDS = int(os.environ.get('DJANGO_HSTS_SECONDS', '0'))
SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https') if os.environ.get('DJANGO_TRUST_PROXY_SSL', 'False').lower() == 'true' else None
LOGGING = {'version':1,'disable_existing_loggers':False,'handlers':{'console':{'class':'logging.StreamHandler'}},'loggers':{'django':{'handlers':['console'],'level':os.environ.get('DJANGO_LOG_LEVEL','INFO')}}}

# Official timetable Google Sheet used by /api/timetable/sync-sheet/.
GOOGLE_SHEET_ID = os.environ.get('GOOGLE_SHEET_ID', '')
# Email every faculty member on each publish. Keep off on machines with real addresses used for testing.
FACULTY_PUBLISH_EMAIL = os.environ.get('FACULTY_PUBLISH_EMAIL', 'False') == 'True'

# Broadcast mail to faculty. BROADCAST_TEST_ADDRESS sends every mail only to that address (use it in development).
BROADCAST_SUBJECT_PREFIX = os.environ.get('BROADCAST_SUBJECT_PREFIX', '[BBD Scheduler]')
BROADCAST_MAIL_INTERVAL = float(os.environ.get('BROADCAST_MAIL_INTERVAL', '1'))
BROADCAST_TEST_ADDRESS = os.environ.get('BROADCAST_TEST_ADDRESS', '').strip()

# Individual timetable PDFs by email. When EMAIL_TEST_RECIPIENT (or BROADCAST_TEST_ADDRESS) is set, every such mail goes only
# to that address and the subject names the real faculty, so the whole flow can be tried without reaching anyone.
EMAIL_TEST_RECIPIENT = os.environ.get('EMAIL_TEST_RECIPIENT', '').strip() or BROADCAST_TEST_ADDRESS
TIMETABLE_MAIL_PER_MINUTE = int(os.environ.get('TIMETABLE_MAIL_PER_MINUTE', '20'))   # sending speed, to keep the mail provider happy
TIMETABLE_MAIL_RETRIES = int(os.environ.get('TIMETABLE_MAIL_RETRIES', '3'))
TIMETABLE_MAIL_RETRY_DELAY = float(os.environ.get('TIMETABLE_MAIL_RETRY_DELAY', '5'))  # seconds, doubled each retry
TIMETABLE_MAIL_INLINE = False   # tests set True to send in the same thread

# Push notifications (Firebase Cloud Messaging). The service account key is a FILE PATH from the environment, never
# in code. Without it, pushes are skipped and logged. PUSH_TEST_USER_EMAIL limits every push to that one user.
FIREBASE_CREDENTIALS_FILE = os.environ.get('FIREBASE_CREDENTIALS_FILE', '').strip()
PUSH_TEST_USER_EMAIL = os.environ.get('PUSH_TEST_USER_EMAIL', '').strip()
PUSH_INLINE = False   # tests set True

# Industry trainers who are not Faculty records. A sheet name of the short name, or "<name> (Industry Trainer)",
# is kept as an external trainer: shown on the timetable, but no workload, clash check or email.
# Edit this list to add or rename one.
EXTERNAL_TRAINERS = {'IBM': 'IBM Industry Trainer', 'HCL': 'HCL Industry Trainer'}

# Signatures under the printed timetables (section and faculty PDFs, and the on-screen section page).
# Edit names or titles here. First year sections use the same Head as their program for now.
TIMETABLE_SIGNOFF = {
    'heads': {
        'CSE': {'name': 'Dr. Harsh Dev', 'title': 'Head-B.Tech (CSE)'},
        'CSE-AI': {'name': 'Dr. Radhey Shyam', 'title': 'Head-B.Tech (CSE-AI)'},
    },
    'dean': {'name': 'Prof. (Dr.) Praveen Kumar Shukla', 'title': 'Dean (School of Engineering)'},
}
