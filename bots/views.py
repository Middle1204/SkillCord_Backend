from django.db.models import F
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from recommendations.models import UserActivityLog
from skills.models import Skill

from .models import Bot, BotInstalledSkill
from .serializers import (
    BotInstalledSkillSerializer,
    BotSerializer,
    BotSkillInstallSerializer,
    BotSkillUpdateSerializer,
    BotUpsertSerializer,
)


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
    skill = get_object_or_404(
        Skill,
        pk=serializer.validated_data['skill_id'],
        status=Skill.STATUS_ACTIVE,
    )

    if BotInstalledSkill.objects.filter(bot=bot, skill=skill).exists():
        return Response(
            {'detail': '이미 내 봇에 장착된 Skill입니다.'},
            status=status.HTTP_409_CONFLICT,
        )

    installation = BotInstalledSkill.objects.create(
        bot=bot,
        skill=skill,
        custom_config=serializer.validated_data.get('custom_config', {}),
    )
    Skill.objects.filter(pk=skill.pk).update(use_count=F('use_count') + 1)
    UserActivityLog.objects.create(
        user=request.user,
        skill=skill,
        action_type=UserActivityLog.ACTION_INSTALL,
    )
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
    if request.method == 'PATCH':
        serializer = BotSkillUpdateSerializer(
            installation,
            data=request.data,
            partial=True,
        )
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(
            BotInstalledSkillSerializer(installation, context={'request': request}).data
        )

    installation.delete()
    return Response(status=status.HTTP_204_NO_CONTENT)
