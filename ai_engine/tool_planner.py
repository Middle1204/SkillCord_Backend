"""자연어 요청에서 관련 Tool을 먼저 찾고 수행 역할 계획을 만드는 모듈 (LLM 호출 전 1단계)."""

from __future__ import annotations

import re
from typing import Any

# 허용 Tool별 한국어/영문 매칭 키워드
TOOL_KEYWORDS: dict[str, tuple[str, ...]] = {
    'get_members': ('멤버 목록', '전체 멤버', '멤버 조회', '회원 목록', '멤버 수', '인원', '유저 목록', 'member list', 'members'),
    'get_member_by_id': ('특정 멤버', '멤버 상세', '유저 정보', '유저 id', '멤버 id', 'member id'),
    'get_roles': ('역할 목록', '역할 조회', '권한 목록', '역할 수', 'roles'),
    'get_channels': ('채널 목록', '채널 조회', '채팅방 목록', '음성 채널 목록', '카테고리 목록', 'channels'),
    'get_server_info': ('서버 정보', '서버 상태', '부스트', '통계', 'server info'),
    'get_members_by_role': ('역할', '신입', '초보', '정회원', '비활성', '멤버', '역할별', 'role'),
    'filter_members_by_join_date': ('가입일', '가입한', '오래된', '최근', '지난달', '이번 달', '이번 주', '올해', '이전', '이후', '일 넘은', 'join'),
    'create_text_channel': ('채팅방', '텍스트 채널', '채널 생성', '채널 만들', '방 만들', '전용 채널', '비공개 채널', '1:1', '상담방', 'text channel'),
    'create_voice_channel': ('음성 채널', '보이스 채널', '통화방', '음성방', 'voice channel'),
    'create_category': ('카테고리 생성', '카테고리 만들', '새 카테고리', 'category'),
    'rename_channel': ('채널 이름', '채널명 변경', '방 이름', 'rename channel'),
    'delete_channel': ('채널 삭제', '방 삭제', '채팅방 삭제', 'delete channel'),
    'create_thread': ('스레드', '쓰레드', 'thread'),
    'create_role': ('역할 생성', '역할 만들', '새 역할', 'create role'),
    'delete_role': ('역할 삭제', 'delete role'),
    'set_nickname': ('별명', '닉네임', 'nickname'),
    'send_dm': ('dm', '디엠', '개인 메시지', '개인메시지', '쪽지', '귓속말', 'direct message'),
    'pin_message': ('고정', '핀', 'pin'),
    'purge_messages': ('메시지 삭제', '채팅 삭제', '채팅 청소', '도배 삭제', '일괄 삭제', '청소', 'purge'),
    'timeout_member': ('타임아웃', '뮤트', '채팅 금지', '임시 제한', 'timeout', 'mute'),
    'unban_member': ('차단 해제', '언밴', 'unban'),
    'send_channel_message': ('메시지', '공지', '알림', '보내', '전송', '요약', '보여줘', '알려줘', '출력', '안내', 'message', 'notify', 'send'),
    'assign_role': ('역할 부여', '역할 추가', '역할 줘', '부여', '지급', '승급', '웰컴', '환영', 'assign'),
    'remove_role': ('역할 제거', '역할 빼', '회수', '박탈', 'remove role'),
    'kick_member': ('강퇴', '추방', '내보내', '정리', 'kick'),
    'ban_member': ('차단', '밴', '영구 정지', 'ban'),
    'request_user_approval': ('승인', '확인 후', 'approval'),
}

# 현재 화이트리스트에 없는 대표 요청 감지 (정확한 사전 안내용)
UNSUPPORTED_CAPABILITY_RULES: list[tuple[str, tuple[str, ...]]] = [
    ('서버 삭제/초기화 기능', ('서버 삭제', '서버 폭파', 'delete guild', 'delete server')),
    ('관리자 권한 자동 부여 기능', ('관리자 권한 부여', '어드민 권한 부여', 'administrator')),
    ('웹훅 생성·관리 기능', ('웹훅', 'webhook')),
    ('음악·음성 재생 기능', ('음악', '노래', '재생', 'music', 'play ')),
    ('타이머·예약 실행 기능', ('매일', '매주', '정기', '예약', '스케줄', 'cron', 'schedule')),
    ('외부 사이트·API 조회 기능', ('크롤링', '날씨', '주식', '유튜브', '웹사이트', '검색해', 'rss')),
]

RISK_LABELS = {
    'read': '조회 (안전)',
    'write': '변경 (중위험)',
    'high': '위험 (승인 필수)',
}


def _normalize_text(text: str) -> str:
    return re.sub(r'\s+', ' ', (text or '').strip().lower())


def detect_missing_capabilities(prompt: str) -> list[str]:
    lowered = f' {_normalize_text(prompt)} '
    found: list[str] = []
    for label, keywords in UNSUPPORTED_CAPABILITY_RULES:
        if any(kw in lowered for kw in keywords):
            found.append(label)
    return found


def find_relevant_tools(
    prompt: str,
    allowed_tools: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """요청 문장에 맞는 허용 Tool을 우선순위대로 찾아 반환합니다."""
    lowered = _normalize_text(prompt)
    scored: list[tuple[int, int, dict[str, Any]]] = []

    for idx, tool in enumerate(allowed_tools):
        name = tool['name']
        if name == 'request_user_approval':
            continue
        keywords = TOOL_KEYWORDS.get(name, ())
        hits = [kw for kw in keywords if kw in lowered]
        score = sum(2 if ' ' in kw else 1 for kw in hits)
        if name.lower() in lowered:
            score += 3
            hits.append(name)
        if score > 0:
            scored.append((score, -idx, {
                'name': name,
                'risk': tool.get('risk', 'read'),
                'risk_label': RISK_LABELS.get(tool.get('risk', 'read'), tool.get('risk', 'read')),
                'description': tool.get('description', ''),
                'reason': f"키워드 일치: {', '.join(hits[:3])}",
            }))

    # 고위험 도구가 포함되면 승인 단계 Tool 자동 안내
    scored.sort(key=lambda item: (item[0], item[1]), reverse=True)
    matched = [item[2] for item in scored]

    # "보여줘/알려줘/요약" 없이 조회만 있어도 결과 출력 도구가 자연스럽게 따라오는 경우 보강
    matched_names = {m['name'] for m in matched}
    if any(n in matched_names for n in ('get_members', 'get_roles', 'get_channels', 'get_server_info', 'get_members_by_role', 'filter_members_by_join_date')):
        if 'send_channel_message' not in matched_names and not (matched_names & {'assign_role', 'remove_role', 'kick_member', 'ban_member', 'timeout_member', 'set_nickname', 'send_dm', 'create_text_channel'}):
            send_tool = next((t for t in allowed_tools if t['name'] == 'send_channel_message'), None)
            if send_tool:
                matched.append({
                    'name': 'send_channel_message',
                    'risk': send_tool.get('risk', 'write'),
                    'risk_label': RISK_LABELS['write'],
                    'description': send_tool.get('description', ''),
                    'reason': '조회 결과를 채널에 표시하기 위해 추천됨',
                })

    # 고위험 작업이 포함됐으면 request_user_approval을 계획에 명시
    if any(m['risk'] == 'high' for m in matched):
        approval_tool = next((t for t in allowed_tools if t['name'] == 'request_user_approval'), None)
        if approval_tool:
            matched.append({
                'name': 'request_user_approval',
                'risk': 'read',
                'risk_label': '승인 게이트 (자동 삽입)',
                'description': approval_tool.get('description', ''),
                'reason': '고위험 작업 실행 전 사용자 확인을 받기 위해 자동 추가됨',
            })

    return matched


def plan_tools_for_request(
    prompt: str,
    allowed_tools: list[dict[str, Any]],
) -> dict[str, Any]:
    """요청 분석 결과(매칭 Tool, 수행 역할 요약, 미지원 기능, 승인 필요 여부)를 반환합니다."""
    matched = find_relevant_tools(prompt, allowed_tools)
    missing = detect_missing_capabilities(prompt)

    risks = {m['risk'] for m in matched}
    if 'high' in risks:
        risk_level = 'high'
    elif 'write' in risks:
        risk_level = 'medium'
    else:
        risk_level = 'low'

    requires_approval = risk_level == 'high'

    # 핵심 기능이 명백히 미지원이고, 대체 실행 Tool도 전혀 없으면 생성 불가 안내
    can_build = bool(matched) and not missing
    if missing and matched:
        role_summary = (
            f"요청하신 작업에 필요한 {', '.join(missing)}이(가) 현재 지원 범위에 없습니다. "
            '일부 기능만으로는 요청을 온전히 처리할 수 없어 생성을 보류했습니다.'
        )
    elif missing:
        role_summary = (
            f"현재 지원하지 않는 기능({', '.join(missing)})이 포함되어 있어 명령어를 만들 수 없습니다."
        )
    elif not matched:
        role_summary = (
            '요청에 맞는 허용 Tool을 찾지 못했습니다. '
            '멤버/역할/채널 조회, 채널·스레드·역할 생성, 메시지·DM 전송/고정/정리, 별명 변경, 타임아웃, 강퇴·차단 중심으로 다시 설명해 주세요.'
        )
    else:
        tool_descs = ' → '.join(
            m['description'] for m in matched if m['name'] != 'request_user_approval'
        )
        approval_note = ' (실행 전 관리자 승인 단계 자동 포함)' if requires_approval else ''
        role_summary = f'이 스킬은 다음 역할을 수행합니다: {tool_descs}{approval_note}'

    return {
        'prompt': prompt,
        'can_build': can_build,
        'role_summary': role_summary,
        'matched_tools': matched,
        'missing_capabilities': missing,
        'risk_level': risk_level,
        'requires_approval': requires_approval,
    }
