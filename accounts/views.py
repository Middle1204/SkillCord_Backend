from django.contrib.auth import get_user_model
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response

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
