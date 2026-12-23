"""자연어 요청에서 관련 Tool을 먼저 찾고 수행 역할 계획을 만드는 모듈 (LLM 호출 전 1단계)."""

from __future__ import annotations

import json
import logging
import re
from typing import Any, Optional

from ._llm_client import create_openai_client

logger = logging.getLogger(__name__)

DEFAULT_PLANNER_MODEL = 'gpt-4o-mini'
PLANNER_TIMEOUT_SEC = 12.0
PLANNER_MAX_TOKENS = 400
_CODE_FENCE = re.compile(r'^\s*```[a-zA-Z]*\s*\n?(.*?)\n?\s*```\s*$', re.DOTALL)

PLANNER_SYSTEM_PROMPT = """당신은 Discord 봇 SkillCord의 1단계 요청 분석기입니다.
사용자의 자연어 요청을 읽고, 아래 Allowed Tools의 description과 params만 보고 핵심 기능을 구현할 수 있는지 정확하게 판단하세요.

판단 규칙:
1. 반드시 Allowed Tools에 있는 Tool의 name만 사용하세요. 없는 Tool 이름을 지어내지 마세요.
2. 요청의 핵심 동작이 Allowed Tools의 description/params로 가능하면 can_build=true로 응답하고, 필요한 Tool만 고르세요.
   - Tool 1개 또는 여러 개를 조합할 수 있습니다. (예: 멤버 필터링 후 강퇴, 채널 생성 시 private/user_id 옵션 활용)
   - 특정 역할 이름(예: "비활성", "신입")은 서버의 임의 문자열이므로 get_members_by_role의 role_name으로 처리할 수 있습니다.
   - 실행 시점에 사용자가 직접 입력하는 값(메시지 내용, 대상 유저, 역할, 채널, 채널명, 별명, 사유, 개수, 시간 등)은 Discord 슬래시 명령어 인자로 자동 생성됩니다. 따라서 "사용자가 입력한 메시지를 전송", "입력한 이름으로 채널 생성" 같은 요청은 can_build=true입니다. (예: send_channel_message, send_dm, create_text_channel 등)
3. 단어 하나만 겹친다고 관련 없는 조회 Tool(예: get_members_by_role, send_channel_message)을 억지로 고르지 마세요.
   - 특히 기존 객체의 속성·권한을 통째로 복사/복제해야 하는 요청은, 단순히 생성 Tool만 있다면 핵심 기능이 빠진 것이므로 can_build=false입니다.
4. 요청의 핵심 동작이 Allowed Tools에 없을 때만:
   - can_build=false
   - missing_capabilities에 빠진 기능을 한국어로 짧게 나열 (예: ["기존 역할의 권한 복제 기능"], ["음악 재생 기능"])
   - matched_tools=[]
   - role_summary에 지원하지 않는 이유를 한국어로 친절히 안내
5. 요청이 Discord 봇 기능과 무관하면(예: 잡담, 점심 추천) can_build=false, matched_tools=[], missing_capabilities=[]로 응답하세요.
6. request_user_approval은 서버가 고위험 Tool 감지 시 자동으로 추가하므로 matched_tools에 넣지 마세요.
7. 조회(get_*)만 요청된 경우 결과를 출력하기 위해 send_channel_message를 함께 고를 수 있습니다.
8. 반드시 아래 JSON 객체 하나만 출력하세요.

출력 형식:
{
  "can_build": true,
  "matched_tools": [
    {"name": "tool_name", "reason": "이 Tool이 필요한 이유 (한국어 한 줄)"}
  ],
  "missing_capabilities": [],
  "role_summary": "이 스킬이 수행할 역할을 한국어로 자연스럽게 한 줄 요약"
}"""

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


def _parse_json_object(content: Optional[str]) -> Optional[dict[str, Any]]:
    text = (content or '').strip()
    fence = _CODE_FENCE.match(text)
    if fence:
        text = fence.group(1).strip()
    candidates = [text]
    start, end = text.find('{'), text.rfind('}')
    if 0 <= start < end and (start, end) != (0, len(text) - 1):
        candidates.append(text[start:end + 1])
    for candidate in candidates:
        try:
            parsed = json.loads(candidate)
        except (json.JSONDecodeError, TypeError):
            continue
        if isinstance(parsed, dict):
            return parsed
    return None


def _build_tools_digest(allowed_tools: list[dict[str, Any]]) -> str:
    compact = [
        {
            'name': t['name'],
            'risk': t.get('risk', 'read'),
            'description': t.get('description', ''),
            'params': list(((t.get('parameters') or {}).get('properties') or {}).keys()),
        }
        for t in allowed_tools
        if t.get('name') != 'request_user_approval'
    ]
    return json.dumps(compact, ensure_ascii=False)


def _finalize_plan_result(
    prompt: str,
    matched: list[dict[str, Any]],
    missing: list[str],
    allowed_tools: list[dict[str, Any]],
    *,
    can_build: bool,
    role_summary: str,
    planner_source: str,
) -> dict[str, Any]:
    # 고위험 작업이 포함됐으면 request_user_approval을 계획에 명시 (결정론적 안전 보장)
    if any(m['risk'] == 'high' for m in matched) and not any(
        m['name'] == 'request_user_approval' for m in matched
    ):
        approval_tool = next((t for t in allowed_tools if t['name'] == 'request_user_approval'), None)
        if approval_tool:
            matched.append({
                'name': 'request_user_approval',
                'risk': 'read',
                'risk_label': '승인 게이트 (자동 삽입)',
                'description': approval_tool.get('description', ''),
                'reason': '고위험 작업 실행 전 사용자 확인을 받기 위해 자동 추가됨',
            })

    risks = {m['risk'] for m in matched}
    if 'high' in risks:
        risk_level = 'high'
    elif 'write' in risks:
        risk_level = 'medium'
    else:
        risk_level = 'low'

    requires_approval = risk_level == 'high'
    final_can_build = bool(can_build) and bool(matched) and not missing

    summary = (role_summary or '').strip()
    if not summary:
        if missing and matched:
            summary = (
                f"요청하신 작업에 필요한 {', '.join(missing)}이(가) 현재 지원 범위에 없습니다. "
                '일부 기능만으로는 요청을 온전히 처리할 수 없어 생성을 보류했습니다.'
            )
        elif missing:
            summary = (
                f"현재 지원하지 않는 기능({', '.join(missing)})이 포함되어 있어 명령어를 만들 수 없습니다."
            )
        elif not matched:
            summary = (
                '요청에 맞는 허용 Tool을 찾지 못했습니다. '
                '멤버/역할/채널 조회, 채널·스레드·역할 생성, 메시지·DM 전송/고정/정리, 별명 변경, 타임아웃, 강퇴·차단 중심으로 다시 설명해 주세요.'
            )
        else:
            tool_descs = ' → '.join(
                m['description'] for m in matched if m['name'] != 'request_user_approval'
            )
            approval_note = ' (실행 전 관리자 승인 단계 자동 포함)' if requires_approval else ''
            summary = f'이 스킬은 다음 역할을 수행합니다: {tool_descs}{approval_note}'
    elif final_can_build and requires_approval and '승인' not in summary:
        summary = f'{summary} (실행 전 관리자 승인 단계 자동 포함)'

    return {
        'prompt': prompt,
        'can_build': final_can_build,
        'role_summary': summary,
        'matched_tools': matched,
        'missing_capabilities': missing,
        'risk_level': risk_level,
        'requires_approval': requires_approval,
        'planner_source': planner_source,
    }


def _plan_tools_with_llm(
    prompt: str,
    allowed_tools: list[dict[str, Any]],
    *,
    api_key: str,
    base_url: Optional[str] = None,
    model: str = DEFAULT_PLANNER_MODEL,
) -> Optional[dict[str, Any]]:
    client = create_openai_client(api_key=api_key, base_url=base_url)
    response = client.chat.completions.create(
        model=model,
        response_format={'type': 'json_object'},
        temperature=0.0,
        max_tokens=PLANNER_MAX_TOKENS,
        timeout=PLANNER_TIMEOUT_SEC,
        messages=[
            {
                'role': 'system',
                'content': f'{PLANNER_SYSTEM_PROMPT}\n\nAllowed Tools:\n{_build_tools_digest(allowed_tools)}',
            },
            {'role': 'user', 'content': prompt},
        ],
    )
    content = response.choices[0].message.content if response.choices else None
    parsed = _parse_json_object(content)
    if parsed is None:
        return None

    allowed_by_name = {
        t['name']: t for t in allowed_tools if t.get('name') != 'request_user_approval'
    }
    matched: list[dict[str, Any]] = []
    seen: set[str] = set()
    raw_matched = parsed.get('matched_tools')
    if isinstance(raw_matched, list):
        for entry in raw_matched:
            if isinstance(entry, str):
                name, reason = entry.strip(), 'AI가 요청 의도에 맞는 Tool로 선택함'
            elif isinstance(entry, dict):
                name = str(entry.get('name') or '').strip()
                reason = str(entry.get('reason') or '').strip() or 'AI가 요청 의도에 맞는 Tool로 선택함'
            else:
                continue
            if name not in allowed_by_name or name in seen:
                continue
            seen.add(name)
            tool = allowed_by_name[name]
            risk = tool.get('risk', 'read')
            matched.append({
                'name': name,
                'risk': risk,
                'risk_label': RISK_LABELS.get(risk, risk),
                'description': tool.get('description', ''),
                'reason': reason[:160],
            })

    missing = [
        str(item).strip()[:160]
        for item in (parsed.get('missing_capabilities') or [])
        if isinstance(item, str) and item.strip()
    ]
    can_build = bool(parsed.get('can_build')) and bool(matched) and not missing
    role_summary = str(parsed.get('role_summary') or '').strip()

    return _finalize_plan_result(
        prompt,
        matched,
        missing,
        allowed_tools,
        can_build=can_build,
        role_summary=role_summary,
        planner_source='llm',
    )


def _plan_tools_with_keywords(
    prompt: str,
    allowed_tools: list[dict[str, Any]],
) -> dict[str, Any]:
    """API 키 미설정 또는 LLM 실패 시 사용하는 키워드 기반 fallback 플래너."""
    matched = find_relevant_tools(prompt, allowed_tools)
    missing = detect_missing_capabilities(prompt)
    return _finalize_plan_result(
        prompt,
        matched,
        missing,
        allowed_tools,
        can_build=bool(matched) and not missing,
        role_summary='',
        planner_source='fallback',
    )


def plan_tools_for_request(
    prompt: str,
    allowed_tools: list[dict[str, Any]],
    *,
    api_key: str = '',
    base_url: Optional[str] = None,
    model: str = DEFAULT_PLANNER_MODEL,
) -> dict[str, Any]:
    """요청 분석 결과(매칭 Tool, 수행 역할 요약, 미지원 기능, 승인 필요 여부)를 반환합니다.

    api_key가 설정되어 있으면 경량 LLM(기본 gpt-4o-mini)으로 의도를 먼저 판단하고,
    키가 없거나 호출/파싱에 실패하면 키워드 기반 fallback으로 안전하게 응답합니다.
    """
    if api_key:
        try:
            planned = _plan_tools_with_llm(
                prompt,
                allowed_tools,
                api_key=api_key,
                base_url=base_url,
                model=model,
            )
            if planned is not None:
                return planned
            logger.warning('LLM tool planner returned unparseable JSON; falling back to keyword planner.')
        except Exception as exc:  # 네트워크/인증/타임아웃 시 fallback
            logger.warning('LLM tool planner failed (%s); falling back to keyword planner.', exc)

    return _plan_tools_with_keywords(prompt, allowed_tools)
