import logging

from django.db.models import F
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from recommendations.models import UserActivityLog
from skills.access import visible_skills
from skills.models import Skill

from .discord_runtime import bot_manager
from .executor import sanitize_command_name
from .models import Bot, BotExecutionLog, BotInstalledSkill
from .serializers import (
    BotExecutionLogSerializer,
    BotInstalledSkillSerializer,
    BotSerializer,
    BotSkillInstallSerializer,
    BotSkillUpdateSerializer,
    BotUpsertSerializer,
)

logger = logging.getLogger(__name__)


def _sync_if_running(bot_id: int) -> None:
    if bot_manager.get_status(bot_id).get('is_running'):
        try:
            bot_manager.sync_commands(bot_id)
        except Exception as exc:
            logger.warning('Command sync failed for bot %s: %s', bot_id, exc)


@api_view(['GET', 'POST', 'DELETE'])
@permission_classes([IsAuthenticated])
def my_bot_detail(request):
    """내 봇 조회, 등록/수정(토큰 암호화 저장), 삭제."""
    if request.method == 'GET':
        bot = Bot.objects.filter(owner=request.user).first()
        if not bot:
            return Response(
                {'detail': '등록된 봇이 없습니다.'},
                status=status.HTTP_404_NOT_FOUND,
            )
        return Response(BotSerializer(bot, context={'request': request}).data)

    if request.method == 'POST':
        serializer = BotUpsertSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        bot = serializer.save(owner=request.user)
        return Response(
            BotSerializer(bot, context={'request': request}).data,
            status=status.HTTP_201_CREATED,
        )

    bot = get_object_or_404(Bot, owner=request.user)
    bot_manager.stop_bot(bot.id)
    bot.delete()
    return Response(status=status.HTTP_204_NO_CONTENT)


@api_view(['GET', 'POST'])
@permission_classes([IsAuthenticated])
def my_bot_skills(request):
    """내 봇에 장착된 Skill 목록 조회 및 새 Skill 장착."""
    bot = get_object_or_404(Bot, owner=request.user)

    if request.method == 'GET':
        installations = bot.skill_installations.select_related('skill', 'skill__category', 'skill__author')
        return Response(
            BotInstalledSkillSerializer(
                installations,
                many=True,
                context={'request': request},
            ).data
        )

    serializer = BotSkillInstallSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    skill = get_object_or_404(visible_skills(request.user), pk=serializer.validated_data['skill_id'])

    if BotInstalledSkill.objects.filter(bot=bot, skill=skill).exists():
        return Response(
            {'detail': '이미 내 봇에 장착된 Skill입니다.'},
            status=status.HTTP_409_CONFLICT,
        )

    cmd_name = sanitize_command_name(
        serializer.validated_data.get('command_name') or skill.name,
        fallback_id=skill.id,
    )
    installation = BotInstalledSkill.objects.create(
        bot=bot,
        skill=skill,
        command_name=cmd_name,
        custom_config=serializer.validated_data.get('custom_config', {}),
    )
    Skill.objects.filter(pk=skill.pk).update(use_count=F('use_count') + 1)
    UserActivityLog.objects.create(
        user=request.user,
        skill=skill,
        action_type=UserActivityLog.ACTION_INSTALL,
    )
    _sync_if_running(bot.id)
    from recommendations.views import after_install_recommendations

    payload = BotInstalledSkillSerializer(installation, context={'request': request}).data
    payload['recommended_next'] = after_install_recommendations(request, skill.id)
    return Response(payload, status=status.HTTP_201_CREATED)


@api_view(['PATCH', 'DELETE'])
@permission_classes([IsAuthenticated])
def my_bot_skill_detail(request, pk: int):
    """장착된 Skill의 활성화 토글/설정 수정 또는 제거."""
    installation = get_object_or_404(
        BotInstalledSkill,
        pk=pk,
        bot__owner=request.user,
    )
    bot_id = installation.bot_id
    if request.method == 'PATCH':
        serializer = BotSkillUpdateSerializer(
            installation,
            data=request.data,
            partial=True,
        )
        serializer.is_valid(raise_exception=True)
        serializer.save()
        _sync_if_running(bot_id)
        return Response(
            BotInstalledSkillSerializer(installation, context={'request': request}).data
        )

    installation.delete()
    _sync_if_running(bot_id)
    return Response(status=status.HTTP_204_NO_CONTENT)


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def my_bot_start(request):
    """암호화 저장된 토큰으로 내 Discord 봇을 실제 온라인 연결하고 명령어를 동기화."""
    bot = get_object_or_404(Bot, owner=request.user)
    try:
        bot_manager.start_bot(bot.id)
    except Exception as exc:
        return Response({'detail': str(exc)}, status=status.HTTP_400_BAD_REQUEST)
    bot.refresh_from_db()
    return Response(BotSerializer(bot, context={'request': request}).data)


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def my_bot_stop(request):
    """실행 중인 내 Discord 봇 연결을 중지."""
    bot = get_object_or_404(Bot, owner=request.user)
    bot_manager.stop_bot(bot.id)
    bot.refresh_from_db()
    return Response(BotSerializer(bot, context={'request': request}).data)


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def my_bot_sync_commands(request):
    """장착된 활성 Skill 목록을 Discord 슬래시 커맨드로 수동 동기화."""
    bot = get_object_or_404(Bot, owner=request.user)
    if not bot_manager.get_status(bot.id).get('is_running'):
        return Response(
            {'detail': '봇이 오프라인입니다. 먼저 봇 연결(실행)을 시작해 주세요.'},
            status=status.HTTP_400_BAD_REQUEST,
        )
    cmds = bot_manager.sync_commands(bot.id)
    bot.refresh_from_db()
    return Response(
        {
            'synced_commands': cmds,
            'bot': BotSerializer(bot, context={'request': request}).data,
        }
    )


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def my_bot_skill_execute(request, pk: int):
    """웹 패널에서 장착된 Skill을 실제 연결된 Discord 서버에서 즉시 실행."""
    installation = get_object_or_404(
        BotInstalledSkill.objects.select_related('skill', 'bot'),
        pk=pk,
        bot__owner=request.user,
    )
    if not installation.skill.is_executable:
        return Response(
            {'detail': '실행 가능한 steps가 없는 참고용 Skill입니다.'},
            status=status.HTTP_400_BAD_REQUEST,
        )
    if installation.skill.risk_level == Skill.RISK_HIGH and not request.data.get('confirmed'):
        return Response(
            {'detail': '고위험 Skill 실행 전 사용자 확인(confirmed=true)이 필요합니다.'},
            status=status.HTTP_400_BAD_REQUEST,
        )
    try:
        result = bot_manager.execute_from_web(
            installation.bot_id,
            installation.id,
            guild_id=str(request.data.get('guild_id') or ''),
            channel_id=str(request.data.get('channel_id') or ''),
            actor_name=request.user.username,
        )
    except Exception as exc:
        return Response({'detail': str(exc)}, status=status.HTTP_400_BAD_REQUEST)
    return Response(result, status=status.HTTP_200_OK)


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def my_bot_logs(request):
    """내 봇의 최근 Discord/웹 실행 이력 조회."""
    bot = get_object_or_404(Bot, owner=request.user)
    logs = BotExecutionLog.objects.filter(bot=bot)[:30]
    return Response(BotExecutionLogSerializer(logs, many=True).data)
