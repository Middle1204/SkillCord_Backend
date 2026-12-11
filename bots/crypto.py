from cryptography.fernet import Fernet
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured


def _get_fernet() -> Fernet:
    key = getattr(settings, 'BOT_TOKEN_MASTER_KEY', '')
    if not key:
        raise ImproperlyConfigured(
            'BOT_TOKEN_MASTER_KEY 환경변수가 설정되지 않았습니다.'
        )
    return Fernet(key.encode('utf-8'))


def encrypt_bot_token(raw_token: str) -> str:
    """Discord Bot Token을 Fernet 대칭키로 암호화합니다."""
    return _get_fernet().encrypt(raw_token.encode('utf-8')).decode('utf-8')


def decrypt_bot_token(encrypted_token: str) -> str:
    """저장된 암호문을 복호화합니다 (내부 워커 실행 시에만 사용)."""
    return _get_fernet().decrypt(encrypted_token.encode('utf-8')).decode('utf-8')


def mask_bot_token(raw_token: str) -> str:
    """API 응답 표시용 마스킹 문자열을 생성합니다."""
    if len(raw_token) <= 8:
        return '****'
    return f'{raw_token[:4]}...****{raw_token[-4:]}'
