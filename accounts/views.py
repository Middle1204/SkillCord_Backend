from django.contrib.auth import get_user_model
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework_simplejwt.tokens import RefreshToken

from .discord_oauth import (
    DiscordOAuthError,
    build_authorize_url,
    exchange_code_for_token,
    fetch_discord_guilds,
    fetch_discord_user,
    find_or_create_discord_user,
    get_discord_social_account,
    is_discord_oauth_configured,
    sign_oauth_state,
    verify_oauth_state,
)
from .models import UserFollow
from .serializers import UserProfileSerializer

User = get_user_model()


@api_view(['GET', 'PATCH'])
@permission_classes([IsAuthenticated])
def my_profile(request):
    """현재 로그인한 사용자의 프로필 조회 및 수정."""
    if request.method == 'GET':
        serializer = UserProfileSerializer(request.user, context={'request': request})
        return Response(serializer.data)

    serializer = UserProfileSerializer(
        request.user,
        data=request.data,
        partial=True,
        context={'request': request},
    )
    serializer.is_valid(raise_exception=True)
    serializer.save()
    return Response(serializer.data)


@api_view(['GET'])
@permission_classes([AllowAny])
def user_profile_detail(request, username: str):
    """특정 사용자의 공개 프로필 조회."""
    target = get_object_or_404(User, username=username)
    serializer = UserProfileSerializer(target, context={'request': request})
    return Response(serializer.data)


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def toggle_follow(request, username: str):
    """특정 사용자 팔로우 / 언팔로우 토글."""
    target = get_object_or_404(User, username=username)
    if target == request.user:
        return Response(
            {'detail': '자기 자신은 팔로우할 수 없습니다.'},
            status=status.HTTP_400_BAD_REQUEST,
        )

    relation, created = UserFollow.objects.get_or_create(
        follower=request.user,
        following=target,
    )
    if not created:
        relation.delete()
        is_following = False
    else:
        is_following = True

    return Response(
        {
            'username': target.username,
            'is_following': is_following,
            'followers_count': target.followers.count(),
        }
    )


@api_view(['GET'])
@permission_classes([AllowAny])
def discord_login_url(request):
    """Discord OAuth2 로그인(연동 계정 없으면 자동 회원가입) URL을 반환합니다."""
    if not is_discord_oauth_configured():
        return Response(
            {
                'detail': 'Discord OAuth 설정(DISCORD_CLIENT_ID, DISCORD_CLIENT_SECRET)이 서버에 아직 등록되지 않았습니다.',
                'error_code': 'DISCORD_OAUTH_NOT_CONFIGURED',
            },
            status=status.HTTP_503_SERVICE_UNAVAILABLE,
        )
    redirect_path = request.query_params.get('redirect', '/')
    state = sign_oauth_state(redirect_path)
    return Response(
        {
            'authorize_url': build_authorize_url(state),
            'state': state,
        }
    )


@api_view(['POST'])
@permission_classes([AllowAny])
def discord_callback(request):
    """Discord OAuth2 콜백: state 검증 → 토큰 교환 → 계정 조회/자동가입 → JWT 발급."""
    if not is_discord_oauth_configured():
        return Response(
            {
                'detail': 'Discord OAuth 설정(DISCORD_CLIENT_ID, DISCORD_CLIENT_SECRET)이 서버에 아직 등록되지 않았습니다.',
                'error_code': 'DISCORD_OAUTH_NOT_CONFIGURED',
            },
            status=status.HTTP_503_SERVICE_UNAVAILABLE,
        )
    code = str(request.data.get('code') or '').strip()
    state = str(request.data.get('state') or '').strip()
    if not code:
        return Response(
            {'detail': 'Discord 인증 코드(code)가 없습니다.'},
            status=status.HTTP_400_BAD_REQUEST,
        )

    try:
        redirect_path = verify_oauth_state(state)
        access_token = exchange_code_for_token(code)
        discord_user = fetch_discord_user(access_token)
        manageable_guilds = fetch_discord_guilds(access_token)
        user, is_new_user = find_or_create_discord_user(discord_user, manageable_guilds)
    except DiscordOAuthError as exc:
        return Response({'detail': exc.message}, status=exc.status_code)

    refresh = RefreshToken.for_user(user)
    serializer = UserProfileSerializer(user, context={'request': request})
    return Response(
        {
            'access': str(refresh.access_token),
            'refresh': str(refresh),
            'user': serializer.data,
            'is_new_user': is_new_user,
            'redirect': redirect_path,
            'guilds': manageable_guilds,
        },
        status=status.HTTP_200_OK,
    )


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def discord_guilds(request):
    """연동된 Discord 계정에서 본인이 소유하거나 관리 권한이 있는 서버 목록 반환."""
    social = get_discord_social_account(request.user)
    if social is None:
        return Response(
            {
                'is_linked': False,
                'discord_id': '',
                'guilds': [],
            }
        )
    extra = social.extra_data if isinstance(social.extra_data, dict) else {}
    guilds = extra.get('guilds') if isinstance(extra.get('guilds'), list) else []
    return Response(
        {
            'is_linked': True,
            'discord_id': social.uid,
            'guilds': guilds,
        }
    )
