"""
선언형 Skill JSON 화이트리스트 및 위험도 검증 모듈.

- Tool 위험도(contracts.ALLOWED_TOOLS의 risk): read / write / high
- Skill 위험도(ValidationResult.risk_level): low / medium / high
  (high Tool이 하나라도 있으면 high, write만 있으면 medium, 나머지는 low)
- 승인 단계(request_user_approval)는 LLM이 아니라 이 검증기가 넣는다.
  high Tool 바로 앞에 승인 단계가 없으면 자동으로 넣고 order를 1부터 다시 매긴다.
"""

import re

from .contracts import (
    ALLOWED_TOOL_NAMES,
    ALLOWED_TOOLS,
    HIGH_RISK_TOOLS,
    WRITE_RISK_TOOLS,
    ValidationResult,
)

APPROVAL_TOOL = 'request_user_approval'

# 검증 오류 코드 (「Agent 흐름·에러 처리」 에러 대응표)
ERROR_EMPTY_STEPS = 'EMPTY_STEPS'
ERROR_UNKNOWN_TOOL = 'UNKNOWN_TOOL'
ERROR_INVALID_ARGS = 'INVALID_ARGS'
ERROR_INVALID_ORDER = 'INVALID_ORDER'  # 공개 검증 규칙 1 (order가 1부터 빠짐없이)

# 대상 인자: 비워 두면 바로 앞 단계 결과 전체가 대상이 된다 (「형식·검증 규칙」 ①)
TARGET_ARGS = {'user_id'}

_TOOL_PARAMS = {tool['name']: tool.get('parameters') or {} for tool in ALLOWED_TOOLS}
_JSON_TYPES = {
    'string': (str,),
    'integer': (int,),
    'number': (int, float),
    'boolean': (bool,),
    'array': (list,),
    'object': (dict,),
}

# 공개 검증 규칙 7 (「형식·검증 규칙」 ④): 서버마다 다른 값이 고정돼 있으면 경고
WARNING_HARDCODED_ID = 'HARDCODED_ID'
_SNOWFLAKE = re.compile(r'^\d{15,21}$')  # 디스코드 ID (숫자 17~20자리 안팎)
_MENTION = re.compile(r'<(#|@&|@!?)(\d{15,21})>')  # <#채널> <@&역할> <@멤버>
_MENTION_KIND = {'#': 'channel', '@&': 'role', '@': 'member', '@!': 'member'}
_ARG_KIND = {'channel_id': 'channel', 'role_id': 'role', 'user_id': 'member'}


def insert_approval_steps(steps: list[dict]) -> list[dict]:
    """high 위험 Tool 바로 앞에 승인 단계를 넣은 새 steps를 돌려준다.

    - 바로 앞 단계가 이미 같은 Tool에 대한 승인 단계면 다시 넣지 않는다.
    - order 순으로 정렬한 뒤 1부터 다시 번호를 매긴다.
    - 입력 리스트는 바꾸지 않는다.
    """
    ordered = sorted(
        steps,
        key=lambda s: s.get('order', 0) if isinstance(s.get('order'), int) else 0,
    )
    result: list[dict] = []
    for step in ordered:
        tool_name = step.get('tool')
        if tool_name in HIGH_RISK_TOOLS:
            prev = result[-1] if result else None
            already_approved = (
                prev is not None
                and prev.get('tool') == APPROVAL_TOOL
                and prev.get('args', {}).get('action') in (None, tool_name)
            )
            if not already_approved:
                result.append({'tool': APPROVAL_TOOL, 'args': {'action': tool_name}})
        result.append(dict(step))

    for idx, step in enumerate(result, start=1):
        step['order'] = idx
    return result


def _type_ok(value, json_type: str) -> bool:
    expected = _JSON_TYPES.get(json_type)
    if expected is None:
        return True
    if isinstance(value, bool) and json_type in ('integer', 'number'):
        return False  # bool은 int의 하위 타입이라 따로 막는다
    return isinstance(value, expected)


def check_args(tool_name: str, args: dict, has_previous_step: bool) -> list[str]:
    """args가 contracts.py의 parameters(JSON Schema)에 맞는지 본다. 문제 목록(한국어)을 돌려준다.

    - 모르는 인자, 타입이 틀린 인자, 빠진 필수 인자를 찾는다.
    - 대상 인자(user_id)는 앞 단계가 있으면 비워도 된다. 앞 단계 결과가 대상이 되기 때문이다.
    """
    schema = _TOOL_PARAMS.get(tool_name, {})
    properties = schema.get('properties', {})
    problems: list[str] = []
    for name, value in args.items():
        if name not in properties:
            problems.append(f'{tool_name}에는 {name} 인자가 없습니다.')
        elif not _type_ok(value, properties[name].get('type', '')):
            problems.append(f'{tool_name}의 {name} 형식이 맞지 않습니다 ({properties[name].get("type")} 필요).')
    for name in schema.get('required', []):
        if name in args and args[name] not in ('', None):
            continue
        if name in TARGET_ARGS and has_previous_step:
            continue
        problems.append(f'{tool_name}에 필요한 {name} 인자가 없습니다.')
    return problems


def find_step_errors(steps) -> list[tuple[str, str]]:
    """steps의 오류를 (코드, 한국어 메시지) 목록으로 돌려준다. 비어 있으면 통과.

    공개 검증 규칙 1(빈 steps)·2(UNKNOWN_TOOL)·3(INVALID_ARGS)에 해당한다.
    """
    if not isinstance(steps, list) or not steps:
        return [(ERROR_EMPTY_STEPS, 'steps는 최소 1개 이상의 작업 단계를 포함하는 리스트여야 합니다.')]

    errors: list[tuple[str, str]] = []
    for idx, step in enumerate(steps, start=1):
        if not isinstance(step, dict):
            errors.append((ERROR_INVALID_ARGS, f'{idx}번째 step은 객체(dict)여야 합니다.'))
            continue
        tool_name = step.get('tool')
        if not isinstance(tool_name, str) or tool_name not in ALLOWED_TOOL_NAMES:
            errors.append((ERROR_UNKNOWN_TOOL, f'{idx}번째 step의 tool({tool_name!r})은 허용되지 않은 기능입니다.'))
            continue
        args = step.get('args', {})
        if args is None:
            args = {}
        if not isinstance(args, dict):
            errors.append((ERROR_INVALID_ARGS, f'{idx}번째 step의 args는 객체(dict)여야 합니다.'))
            continue
        for problem in check_args(tool_name, args, has_previous_step=idx > 1):
            errors.append((ERROR_INVALID_ARGS, f'{idx}번째 step: {problem}'))
    return errors


def _summarize(steps: list[dict]) -> tuple[list[str], str, bool]:
    """(required_tools, risk_level, requires_approval). 승인 단계가 필요하면 required_tools에 넣는다."""
    required_tools: list[str] = []
    for step in steps:
        if step['tool'] not in required_tools:
            required_tools.append(step['tool'])
    if any(tool in HIGH_RISK_TOOLS for tool in required_tools):
        if APPROVAL_TOOL not in required_tools:
            required_tools.append(APPROVAL_TOOL)
        return required_tools, 'high', True
    if any(tool in WRITE_RISK_TOOLS for tool in required_tools):
        return required_tools, 'medium', False
    return required_tools, 'low', False


def validate_skill(skill_payload: dict) -> ValidationResult:
    """Skill steps가 허용된 Tool 화이트리스트와 인자 스키마를 지키는지 검증합니다.

    검증을 통과하면 skill_payload['steps']를 승인 단계가 들어간 steps로 바꿔 둔다.
    (호출하는 쪽이 draft['steps']를 그대로 저장해도 승인 단계가 빠지지 않게 하려는 것)
    """
    steps = skill_payload.get('steps')
    errors = find_step_errors(steps)
    if errors:
        return ValidationResult(is_valid=False, errors=[message for _, message in errors])

    required_tools, risk_level, requires_approval = _summarize(steps)
    if requires_approval:
        skill_payload['steps'] = insert_approval_steps(steps)

    return ValidationResult(
        is_valid=True,
        required_tools=required_tools,
        risk_level=risk_level,
        requires_approval=requires_approval,
        is_executable=True,
        errors=[],
    )


def find_hardcoded_ids(steps: list[dict]) -> list[dict]:
    """steps 안에 고정된 디스코드 ID를 찾는다 (공개 검증 규칙 7, 경고 HARDCODED_ID).

    - `*_id` 인자에 숫자 ID가 그대로 들어 있는 경우
    - 글(content 등) 안에 <#채널> <@멤버> <@&역할> 멘션이 들어 있는 경우
    '대상멤버ID' 같은 자리표시 글이나 빈 값은 고정 ID로 보지 않는다.

    돌려주는 목록은 "가져갈 때 다시 골라야 하는 값" 목록으로도 쓴다:
    [{'order': 2, 'arg': 'channel_id', 'kind': 'channel', 'value': '1234...'}]
    kind: channel / member / role. 실패가 아니라 경고이므로 steps는 바꾸지 않는다.
    """
    found: list[dict] = []
    if not isinstance(steps, list):
        return found
    for idx, step in enumerate(steps, start=1):
        if not isinstance(step, dict) or not isinstance(step.get('args'), dict):
            continue
        order = step.get('order') if isinstance(step.get('order'), int) else idx
        for arg, value in step['args'].items():
            if isinstance(value, int) and not isinstance(value, bool):
                value = str(value)
            if not isinstance(value, str):
                continue
            if arg.endswith('_id') and _SNOWFLAKE.match(value.strip()):
                kind = _ARG_KIND.get(arg, arg[:-3])
                found.append({'order': order, 'arg': arg, 'kind': kind, 'value': value.strip()})
                continue
            for prefix, snowflake in _MENTION.findall(value):
                found.append(
                    {'order': order, 'arg': arg, 'kind': _MENTION_KIND[prefix], 'value': snowflake}
                )
    return found


# 공개 전 검증 경고 코드 (「형식·검증 규칙」 ④)
WARNING_REQUIRED_TOOLS_FIXED = 'REQUIRED_TOOLS_FIXED'  # 규칙 4
WARNING_RISK_ADJUSTED = 'RISK_ADJUSTED'                # 규칙 5·6


def check_skill_for_publish(skill: dict) -> dict:
    """커뮤니티에 공개하기 전 검증 (「형식·검증 규칙」 ④의 규칙 1~7).

    입력: Skill dict (steps, required_tools, risk_level, 선택: requires_approval)
    반환: {
        'ok': bool,                # errors가 없으면 True (공개 가능)
        'errors': [{'code', 'message'}],     # 규칙 1~3: 공개를 막음
        'warnings': [{'code', 'message', ...}],  # 규칙 4~7: 고친 fixed_skill로 공개 가능
        'fixed_skill': dict | None,  # 규칙 4~6을 자동으로 고친 Skill (errors가 있으면 None)
    }
    HARDCODED_ID 경고에는 'items'(가져갈 때 다시 골라야 하는 값 목록)가 붙는다.
    입력 dict는 바꾸지 않는다.
    """
    steps = skill.get('steps')
    errors = [{'code': code, 'message': message} for code, message in find_step_errors(steps)]

    if not errors:
        orders = [step.get('order') for step in steps]
        if orders != list(range(1, len(steps) + 1)):
            errors.append({
                'code': ERROR_INVALID_ORDER,
                'message': 'steps의 order는 1부터 빠짐없이 차례대로 이어져야 합니다.',
            })
    if errors:
        return {'ok': False, 'errors': errors, 'warnings': [], 'fixed_skill': None}

    warnings: list[dict] = []
    fixed_steps = insert_approval_steps(steps)
    required_tools, risk_level, requires_approval = _summarize(fixed_steps)

    if set(skill.get('required_tools') or []) != set(required_tools):
        warnings.append({
            'code': WARNING_REQUIRED_TOOLS_FIXED,
            'message': '사용하는 기능 목록을 실제 단계에 맞게 고쳤어요.',
        })
    if len(fixed_steps) != len(steps) or skill.get('risk_level') != risk_level:
        warnings.append({
            'code': WARNING_RISK_ADJUSTED,
            'message': '위험한 작업이 있어 위험도와 승인 단계를 맞게 고쳤어요.',
        })
    hardcoded = find_hardcoded_ids(fixed_steps)
    if hardcoded:
        warnings.append({
            'code': WARNING_HARDCODED_ID,
            'message': '서버마다 다른 값(채널·멤버·역할)이 들어 있어요. 가져갈 때 다시 골라야 해요.',
            'items': hardcoded,
        })

    fixed_skill = {
        **skill,
        'steps': fixed_steps,
        'required_tools': required_tools,
        'risk_level': risk_level,
        'requires_approval': requires_approval,
        'is_executable': True,
    }
    return {'ok': True, 'errors': [], 'warnings': warnings, 'fixed_skill': fixed_skill}
