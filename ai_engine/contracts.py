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
