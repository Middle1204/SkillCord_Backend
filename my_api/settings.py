"""
Django settings for my_api project (SkillCord v2).
"""

import os
from datetime import timedelta
from pathlib import Path

try:
    from dotenv import load_dotenv
except ImportError:  # pragma: no cover - fallback before pip install
    load_dotenv = None

BASE_DIR = Path(__file__).resolve().parent.parent

if load_dotenv is not None:
    load_dotenv(BASE_DIR / '.env')

# .env에 OPENAI_BASE_URL= 이 비어 있으면 openai SDK가 빈 문자열을 URL로 인식하므로 제거
if os.environ.get('OPENAI_BASE_URL') == '':
    os.environ.pop('OPENAI_BASE_URL', None)


def _split_csv(value: str, default: list[str]) -> list[str]:
    if not value:
        return default
    return [item.strip() for item in value.split(',') if item.strip()]


SECRET_KEY = os.getenv(
    'DJANGO_SECRET_KEY',
    'django-insecure-dev-only-change-before-production',
)
DEBUG = os.getenv('DJANGO_DEBUG', 'True').lower() in ('1', 'true', 'yes')
ALLOWED_HOSTS = _split_csv(
    os.getenv('DJANGO_ALLOWED_HOSTS', ''),
    ['127.0.0.1', 'localhost'],
)

INSTALLED_APPS = [
    # SkillCord root-level apps
    'accounts',
    'bots',
    'skills',
    'community',
    'agents',
    'recommendations',

    # Third-party
    'rest_framework',
    'rest_framework.authtoken',
    'dj_rest_auth',
    'corsheaders',
    'django.contrib.sites',
    'allauth',
    'allauth.account',
    'allauth.socialaccount',
    'dj_rest_auth.registration',
    'rest_framework_simplejwt',
    'drf_spectacular',

    # Django built-in
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
]

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'corsheaders.middleware.CorsMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
    'allauth.account.middleware.AccountMiddleware',
]

ROOT_URLCONF = 'my_api.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
            ],
        },
    },
]

WSGI_APPLICATION = 'my_api.wsgi.application'

DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.sqlite3',
        'NAME': BASE_DIR / 'db.sqlite3',
    }
}

AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator'},
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator'},
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
    {'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator'},
]

LANGUAGE_CODE = 'ko-kr'
TIME_ZONE = 'Asia/Seoul'
USE_I18N = True
USE_TZ = True

STATIC_URL = 'static/'
DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

AUTH_USER_MODEL = 'accounts.User'
SITE_ID = 1

CORS_ALLOWED_ORIGINS = _split_csv(
    os.getenv('CORS_ALLOWED_ORIGINS', ''),
    ['http://127.0.0.1:5173', 'http://localhost:5173'],
)

REST_FRAMEWORK = {
    'DEFAULT_AUTHENTICATION_CLASSES': [
        'rest_framework_simplejwt.authentication.JWTAuthentication',
    ],
    'DEFAULT_PERMISSION_CLASSES': [
        'rest_framework.permissions.AllowAny',
    ],
    'DEFAULT_PAGINATION_CLASS': 'rest_framework.pagination.PageNumberPagination',
    'PAGE_SIZE': 12,
    'DEFAULT_SCHEMA_CLASS': 'drf_spectacular.openapi.AutoSchema',
    'DEFAULT_THROTTLE_RATES': {
        'agent_generate': '5/min',
    },
}

SPECTACULAR_SETTINGS = {
    'TITLE': 'SkillCord API',
    'DESCRIPTION': 'SkillCord 백엔드 REST API 문서 (인증·봇·스킬·커뮤니티·AI 에이전트·추천)',
    'VERSION': '1.0.0',
    'SERVE_INCLUDE_SCHEMA': False,
}

ACCOUNT_EMAIL_VERIFICATION = 'none'

REST_AUTH = {
    'REGISTER_SERIALIZER': 'accounts.serializers.CustomRegisterSerializer',
    'USER_DETAILS_SERIALIZER': 'accounts.serializers.UserProfileSerializer',
    'USE_JWT': True,
    'JWT_AUTH_HTTPONLY': False,
}

SIMPLE_JWT = {
    'ACCESS_TOKEN_LIFETIME': timedelta(minutes=30),
    'REFRESH_TOKEN_LIFETIME': timedelta(days=7),
    'ROTATE_REFRESH_TOKENS': False,
}

# Security & AI Keys (Server-only)
BOT_TOKEN_MASTER_KEY = os.getenv('BOT_TOKEN_MASTER_KEY', '')
OPENAI_API_KEY = os.getenv('OPENAI_API_KEY', '')
GMS_KEY = os.getenv('GMS_KEY', '')
DEFAULT_GMS_BASE_URL = 'https://gms.ssafy.io/gmsapi/api.openai.com/v1'
OPENAI_BASE_URL = os.getenv('OPENAI_BASE_URL', '').strip() or (
    DEFAULT_GMS_BASE_URL if GMS_KEY and not OPENAI_API_KEY else ''
)

# Discord OAuth2 (Login + Manageable Guilds)
DISCORD_CLIENT_ID = os.getenv('DISCORD_CLIENT_ID', '').strip()
DISCORD_CLIENT_SECRET = os.getenv('DISCORD_CLIENT_SECRET', '').strip()
DISCORD_REDIRECT_URI = os.getenv(
    'DISCORD_REDIRECT_URI',
    'http://127.0.0.1:5173/auth/discord/callback',
).strip()
