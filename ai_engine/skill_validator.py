"""
선언형 Skill JSON 화이트리스트 및 위험도 검증 모듈.

- Tool 위험도(contracts.ALLOWED_TOOLS의 risk): read / write / high
- Skill 위험도(ValidationResult.risk_level): low / medium / high
  (high Tool이 하나라도 있으면 high, write만 있으면 medium, 나머지는 low)
- 승인 단계(request_user_approval)는 LLM이 아니라 이 검증기가 넣는다.
  high Tool 바로 앞에 승인 단계가 없으면 자동으로 넣고 order를 1부터 다시 매긴다.
"""

from .contracts import (
    ALLOWED_TOOL_NAMES,
    HIGH_RISK_TOOLS,
    WRITE_RISK_TOOLS,
    ValidationResult,
)

APPROVAL_TOOL = 'request_user_approval'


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


def validate_skill(skill_payload: dict) -> ValidationResult:
    """Skill steps가 허용된 Tool 화이트리스트와 스키마를 준수하는지 검증합니다.

    검증을 통과하면 skill_payload['steps']를 승인 단계가 들어간 steps로 바꿔 둔다.
    (호출하는 쪽이 draft['steps']를 그대로 저장해도 승인 단계가 빠지지 않게 하려는 것)
    """
    steps = skill_payload.get('steps')
    errors: list[str] = []

    if not isinstance(steps, list) or not steps:
        return ValidationResult(
            is_valid=False,
            errors=['steps는 최소 1개 이상의 작업 단계를 포함하는 리스트여야 합니다.'],
        )

    required_tools: list[str] = []
    seen_tools: set[str] = set()

    for idx, step in enumerate(steps, start=1):
        if not isinstance(step, dict):
            errors.append(f'{idx}번째 step은 객체(dict)여야 합니다.')
            continue

        tool_name = step.get('tool')
        if not isinstance(tool_name, str) or tool_name not in ALLOWED_TOOL_NAMES:
            errors.append(f'{idx}번째 step의 tool({tool_name!r})은 허용되지 않은 기능입니다.')
            continue

        args = step.get('args', {})
        if not isinstance(args, dict):
            errors.append(f'{idx}번째 step의 args는 객체(dict)여야 합니다.')

        if tool_name not in seen_tools:
            seen_tools.add(tool_name)
            required_tools.append(tool_name)

    if errors:
        return ValidationResult(is_valid=False, errors=errors)

    if any(tool in HIGH_RISK_TOOLS for tool in seen_tools):
        risk_level = 'high'
        requires_approval = True
        skill_payload['steps'] = insert_approval_steps(steps)
        if APPROVAL_TOOL not in seen_tools:
            required_tools.append(APPROVAL_TOOL)
    elif any(tool in WRITE_RISK_TOOLS for tool in seen_tools):
        risk_level = 'medium'
        requires_approval = False
    else:
        risk_level = 'low'
        requires_approval = False

    return ValidationResult(
        is_valid=True,
        required_tools=required_tools,
        risk_level=risk_level,
        requires_approval=requires_approval,
        is_executable=True,
        errors=[],
    )
