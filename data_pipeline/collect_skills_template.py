"""
500+ 실제 Skill 데이터를 Django Fixture(skills/fixtures/skills.json)로 변환하기 위한 템플릿.
팀원(데이터/AI 담당)이 공개 오픈소스/API 수집 결과를 연결해 사용합니다.
"""

import json
from pathlib import Path

OUTPUT_PATH = Path(__file__).resolve().parent.parent / 'skills' / 'fixtures' / 'skills.json'


def build_category_fixtures() -> list[dict]:
    categories = [
        (1, '모더레이션', 'moderation', '서버 멤버 관리, 역할 정리, 자동 경고/강퇴'),
        (2, '유틸리티', 'utility', '멤버/역할 조회, 검색, 서버 정보 요약'),
        (3, '웰컴 · 온보딩', 'welcome', '신규 멤버 환영 메시지 및 초기 역할 부여'),
        (4, '알림 · 공지', 'alert', '일정 알림, 공지 전송, 이벤트 안내'),
        (5, '통계 · 분석', 'analytics', '멤버 분포, 역할별 인원 통계'),
    ]
    return [
        {
            'model': 'skills.category',
            'pk': pk,
            'fields': {'name': name, 'slug': slug, 'description': desc},
        }
        for pk, name, slug, desc in categories
    ]


def export_sample_fixture() -> None:
    """초기 연동 테스트용 최소 카테고리 + 예시 Skill fixture 생성."""
    records = build_category_fixtures()
    records.append(
        {
            'model': 'skills.skill',
            'pk': 1,
            'fields': {
                'author': None,
                'category': 1,
                'name': 'kick_by_role',
                'description': '특정 역할을 가진 멤버를 조회한 뒤 관리자 승인을 거쳐 강퇴합니다.',
                'steps': [
                    {'order': 1, 'tool': 'get_members_by_role', 'args': {'role_name': '대상역할'}},
                    {'order': 2, 'tool': 'request_user_approval', 'args': {'action': 'kick_member'}},
                    {'order': 3, 'tool': 'kick_member', 'args': {'reason': '역할 정리'}},
                ],
                'required_tools': ['get_members_by_role', 'request_user_approval', 'kick_member'],
                'risk_level': 'high',
                'source_type': 'collected',
                'is_executable': True,
                'source_url': 'https://github.com/discordjs/discord.js',
                'avg_rating': '4.80',
                'view_count': 120,
                'use_count': 34,
                'status': 'active',
                'version': 1,
                'created_at': '2026-12-11T00:00:00Z',
                'updated_at': '2026-12-11T00:00:00Z',
            },
        }
    )
    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_PATH.write_text(json.dumps(records, ensure_ascii=False, indent=2), encoding='utf-8')


if __name__ == '__main__':
    export_sample_fixture()
    print(f'Wrote starter fixture to {OUTPUT_PATH}')
