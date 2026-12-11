from rest_framework.throttling import UserRateThrottle


class AgentGenerateThrottle(UserRateThrottle):
    """AI API 크레딧 보호를 위한 사용자별 요청 횟수 제한."""

    scope = 'agent_generate'
