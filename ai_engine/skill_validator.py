"""
선언형 Skill JSON 화이트리스트 및 위험도 검증 모듈.
"""

from .contracts import (
    ALLOWED_TOOL_NAMES,
    HIGH_RISK_TOOLS,
    WRITE_RISK_TOOLS,
    ValidationResult,
)


def validate_skill(skill_payload: dict) -> ValidationResult:
    """Skill steps가 허용된 Tool 화이트리스트와 스키마를 준수하는지 검증합니다."""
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
