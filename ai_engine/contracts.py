"""
Backend(Django) <-> AI Engine(순수 Python) 공동 합의 인터페이스 규격.
팀원은 Django ORM을 직접 참조하지 않고 이 파일의 입출력 규격에 맞춰 구현합니다.
"""

from dataclasses import dataclass, field
from typing import Any, TypedDict

ALLOWED_TOOLS: list[dict[str, Any]] = [
    {
        'name': 'get_members',
        'risk': 'read',
        'description': '서버 멤버 목록 조회',
        'parameters': {
            'type': 'object',
            'properties': {
                'limit': {'type': 'integer', 'description': '최대 조회 인원'},
            },
            'required': [],
        },
    },
    {
        'name': 'get_member_by_id',
        'risk': 'read',
        'description': '특정 멤버 상세 조회',
        'parameters': {
            'type': 'object',
            'properties': {
                'user_id': {'type': 'string', 'description': '대상 멤버 ID'},
            },
            'required': ['user_id'],
        },
    },
    {
        'name': 'get_roles',
        'risk': 'read',
        'description': '서버 역할 목록 조회',
        'parameters': {
            'type': 'object',
            'properties': {},
            'required': [],
        },
    },
    {
        'name': 'get_members_by_role',
        'risk': 'read',
        'description': '특정 역할을 가진 멤버 조회',
        'parameters': {
            'type': 'object',
            'properties': {
                'role_name': {'type': 'string', 'description': '대상 역할 이름'},
            },
            'required': ['role_name'],
        },
    },
    {
        'name': 'filter_members_by_join_date',
        'risk': 'read',
        'description': '가입일 기준 멤버 필터링',
        'parameters': {
            'type': 'object',
            'properties': {
                'before': {'type': 'string', 'description': '기준 이전 날짜 (YYYY-MM-DD)'},
                'after': {'type': 'string', 'description': '기준 이후 날짜 (YYYY-MM-DD)'},
            },
            'required': [],
        },
    },
    {
        'name': 'send_channel_message',
        'risk': 'write',
        'description': '지정 채널에 메시지 전송',
        'parameters': {
            'type': 'object',
            'properties': {
                'channel_id': {'type': 'string', 'description': '대상 채널 ID'},
                'content': {'type': 'string', 'description': '전송할 메시지 내용'},
                'summary': {'type': 'boolean', 'description': '요약 메시지 여부'},
            },
            'required': [],
        },
    },
    {
        'name': 'assign_role',
        'risk': 'write',
        'description': '멤버에게 역할 부여',
        'parameters': {
            'type': 'object',
            'properties': {
                'user_id': {'type': 'string', 'description': '대상 멤버 ID'},
                'role_name': {'type': 'string', 'description': '부여할 역할 이름'},
            },
            'required': ['user_id', 'role_name'],
        },
    },
    {
        'name': 'request_user_approval',
        'risk': 'read',
        'description': '위험 작업 전 사용자 승인 요청',
        'parameters': {
            'type': 'object',
            'properties': {
                'action': {'type': 'string', 'description': '승인 대상 위험 Tool 이름'},
            },
            'required': [],
        },
    },
    {
        'name': 'remove_role',
        'risk': 'high',
        'description': '멤버에게서 역할 제거',
        'parameters': {
            'type': 'object',
            'properties': {
                'user_id': {'type': 'string', 'description': '대상 멤버 ID'},
                'role_name': {'type': 'string', 'description': '제거할 역할 이름'},
            },
            'required': ['user_id', 'role_name'],
        },
    },
    {
        'name': 'kick_member',
        'risk': 'high',
        'description': '서버에서 멤버 강퇴',
        'parameters': {
            'type': 'object',
            'properties': {
                'user_id': {'type': 'string', 'description': '대상 멤버 ID'},
                'reason': {'type': 'string', 'description': '강퇴 사유'},
            },
            'required': ['user_id'],
        },
    },
    {
        'name': 'ban_member',
        'risk': 'high',
        'description': '서버에서 멤버 차단',
        'parameters': {
            'type': 'object',
            'properties': {
                'user_id': {'type': 'string', 'description': '대상 멤버 ID'},
                'reason': {'type': 'string', 'description': '차단 사유'},
            },
            'required': ['user_id'],
        },
    },
    # --- Read (서버·채널 조회) ---
    {
        'name': 'get_channels',
        'risk': 'read',
        'description': '서버 채널 목록 조회 (텍스트·음성·카테고리)',
        'parameters': {
            'type': 'object',
            'properties': {
                'channel_type': {
                    'type': 'string',
                    'description': '채널 유형 (all|text|voice|category)',
                },
            },
            'required': [],
        },
    },
    {
        'name': 'get_server_info',
        'risk': 'read',
        'description': '서버 기본 정보 조회 (멤버·채널·역할 수, 부스트 레벨)',
        'parameters': {
            'type': 'object',
            'properties': {},
            'required': [],
        },
    },
    # --- Channel & Thread Management ---
    {
        'name': 'create_text_channel',
        'risk': 'write',
        'description': '텍스트 채널 생성 (private=true로 특정 유저 전용 비공개 채팅방 생성 가능)',
        'parameters': {
            'type': 'object',
            'properties': {
                'channel_name': {'type': 'string', 'description': '생성할 채널 이름'},
                'category_name': {'type': 'string', 'description': '상위 카테고리 이름 (선택)'},
                'topic': {'type': 'string', 'description': '채널 주제 설명 (선택)'},
                'private': {'type': 'boolean', 'description': '비공개(전용) 채널 여부'},
                'user_id': {'type': 'string', 'description': '비공개 채널에 초대할 대상 멤버 ID (선택)'},
            },
            'required': ['channel_name'],
        },
    },
    {
        'name': 'create_voice_channel',
        'risk': 'write',
        'description': '음성 채널 생성',
        'parameters': {
            'type': 'object',
            'properties': {
                'channel_name': {'type': 'string', 'description': '생성할 음성 채널 이름'},
                'category_name': {'type': 'string', 'description': '상위 카테고리 이름 (선택)'},
                'user_limit': {'type': 'integer', 'description': '최대 입장 인원 (0~99, 0은 무제한)'},
            },
            'required': ['channel_name'],
        },
    },
    {
        'name': 'create_category',
        'risk': 'write',
        'description': '채널 카테고리 생성',
        'parameters': {
            'type': 'object',
            'properties': {
                'category_name': {'type': 'string', 'description': '생성할 카테고리 이름'},
            },
            'required': ['category_name'],
        },
    },
    {
        'name': 'rename_channel',
        'risk': 'write',
        'description': '채널 이름 변경 (channel_id를 비우면 현재 채널)',
        'parameters': {
            'type': 'object',
            'properties': {
                'channel_id': {'type': 'string', 'description': '대상 채널 ID (비우면 현재 채널)'},
                'new_name': {'type': 'string', 'description': '변경할 새 채널 이름'},
            },
            'required': ['new_name'],
        },
    },
    {
        'name': 'delete_channel',
        'risk': 'high',
        'description': '지정 채널 삭제',
        'parameters': {
            'type': 'object',
            'properties': {
                'channel_id': {'type': 'string', 'description': '삭제할 채널 ID'},
                'reason': {'type': 'string', 'description': '삭제 사유 (선택)'},
            },
            'required': ['channel_id'],
        },
    },
    {
        'name': 'create_thread',
        'risk': 'write',
        'description': '현재 또는 지정 채널에 스레드 생성',
        'parameters': {
            'type': 'object',
            'properties': {
                'channel_id': {'type': 'string', 'description': '대상 채널 ID (비우면 현재 채널)'},
                'thread_name': {'type': 'string', 'description': '생성할 스레드 이름'},
                'private': {'type': 'boolean', 'description': '비공개 스레드 여부'},
            },
            'required': ['thread_name'],
        },
    },
    # --- Role & Member Profile ---
    {
        'name': 'create_role',
        'risk': 'write',
        'description': '서버에 새 역할 생성',
        'parameters': {
            'type': 'object',
            'properties': {
                'role_name': {'type': 'string', 'description': '생성할 역할 이름'},
                'color': {'type': 'string', 'description': '16진수 색상 코드 예: #5865F2 (선택)'},
                'mentionable': {'type': 'boolean', 'description': '멘션 허용 여부'},
                'hoist': {'type': 'boolean', 'description': '멤버 목록 분리 표시 여부'},
            },
            'required': ['role_name'],
        },
    },
    {
        'name': 'delete_role',
        'risk': 'high',
        'description': '서버에서 역할 삭제',
        'parameters': {
            'type': 'object',
            'properties': {
                'role_name': {'type': 'string', 'description': '삭제할 역할 이름'},
                'reason': {'type': 'string', 'description': '삭제 사유 (선택)'},
            },
            'required': ['role_name'],
        },
    },
    {
        'name': 'set_nickname',
        'risk': 'write',
        'description': '멤버의 서버 별명(닉네임) 변경',
        'parameters': {
            'type': 'object',
            'properties': {
                'user_id': {'type': 'string', 'description': '대상 멤버 ID'},
                'nickname': {'type': 'string', 'description': '변경할 별명 (빈 문자열이면 초기화)'},
            },
            'required': ['user_id', 'nickname'],
        },
    },
    # --- Messaging & Communication ---
    {
        'name': 'send_dm',
        'risk': 'write',
        'description': '대상 멤버에게 개인 메시지(DM) 전송 (최대 10명)',
        'parameters': {
            'type': 'object',
            'properties': {
                'user_id': {'type': 'string', 'description': '대상 멤버 ID'},
                'content': {'type': 'string', 'description': '보낼 DM 내용'},
                'summary': {'type': 'boolean', 'description': '앞 단계 조회 요약 첨부 여부'},
            },
            'required': [],
        },
    },
    {
        'name': 'pin_message',
        'risk': 'write',
        'description': '채널의 특정 또는 가장 최근 메시지 고정',
        'parameters': {
            'type': 'object',
            'properties': {
                'channel_id': {'type': 'string', 'description': '대상 채널 ID (비우면 현재 채널)'},
                'message_id': {'type': 'string', 'description': '고정할 메시지 ID (비우면 가장 최근 메시지)'},
            },
            'required': [],
        },
    },
    {
        'name': 'purge_messages',
        'risk': 'high',
        'description': '채널의 최근 메시지 일괄 삭제 (1~100개)',
        'parameters': {
            'type': 'object',
            'properties': {
                'channel_id': {'type': 'string', 'description': '대상 채널 ID (비우면 현재 채널)'},
                'limit': {'type': 'integer', 'description': '삭제할 최근 메시지 수 (1~100)'},
            },
            'required': ['limit'],
        },
    },
    # --- Moderation ---
    {
        'name': 'timeout_member',
        'risk': 'high',
        'description': '멤버 일정 시간 타임아웃 (채팅·음성 제한, 1~40320분)',
        'parameters': {
            'type': 'object',
            'properties': {
                'user_id': {'type': 'string', 'description': '대상 멤버 ID'},
                'minutes': {'type': 'integer', 'description': '타임아웃 시간(분, 1~40320)'},
                'reason': {'type': 'string', 'description': '타임아웃 사유 (선택)'},
            },
            'required': ['user_id', 'minutes'],
        },
    },
    {
        'name': 'unban_member',
        'risk': 'write',
        'description': '차단된 멤버의 차단 해제',
        'parameters': {
            'type': 'object',
            'properties': {
                'user_id': {'type': 'string', 'description': '차단 해제할 유저 ID'},
                'reason': {'type': 'string', 'description': '해제 사유 (선택)'},
            },
            'required': ['user_id'],
        },
    },
]

ALLOWED_TOOL_NAMES: set[str] = {tool['name'] for tool in ALLOWED_TOOLS}
HIGH_RISK_TOOLS: set[str] = {
    tool['name'] for tool in ALLOWED_TOOLS if tool['risk'] == 'high'
}
WRITE_RISK_TOOLS: set[str] = {
    tool['name'] for tool in ALLOWED_TOOLS if tool['risk'] == 'write'
}


class SkillStep(TypedDict, total=False):
    order: int
    tool: str
    args: dict


class SkillDraft(TypedDict, total=False):
    name: str
    description: str
    category_slug: str
    steps: list[SkillStep]
    token_usage: int


class RecommendationCandidate(TypedDict, total=False):
    id: int
    name: str
    description: str
    tags: list[str]
    category_slug: str
    required_tools: list[str]
    risk_level: str
    avg_rating: float
    review_count: int
    use_count: int


class RecommendationItem(TypedDict):
    skill_id: int
    score: float
    reason: str


@dataclass
class ValidationResult:
    is_valid: bool
    required_tools: list[str] = field(default_factory=list)
    risk_level: str = 'low'
    requires_approval: bool = False
    is_executable: bool = False
    errors: list[str] = field(default_factory=list)
