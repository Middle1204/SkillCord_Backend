from dj_rest_auth.registration.serializers import RegisterSerializer
from django.contrib.auth import get_user_model
from rest_framework import serializers

User = get_user_model()


class CustomRegisterSerializer(RegisterSerializer):
    """회원가입 시 닉네임과 관심 태그를 함께 저장하는 시리얼라이저."""

    nickname = serializers.CharField(max_length=50, required=False, allow_blank=True)
    preferred_tags = serializers.ListField(
        child=serializers.CharField(max_length=30),
        required=False,
        default=list,
    )

    def get_cleaned_data(self):
        data = super().get_cleaned_data()
        data['nickname'] = self.validated_data.get('nickname', '')
        data['preferred_tags'] = self.validated_data.get('preferred_tags', [])
        return data

    def save(self, request):
        user = super().save(request)
        user.nickname = self.validated_data.get('nickname') or user.username
        user.preferred_tags = self.validated_data.get('preferred_tags', [])
        user.save(update_fields=['nickname', 'preferred_tags'])
        return user


class UserPublicSerializer(serializers.ModelSerializer):
    """외부 공개용 최소 사용자 정보 (email 등 민감 정보 제외)."""

    class Meta:
        model = User
        fields = ['id', 'username', 'nickname', 'bio', 'role']


class UserProfileSerializer(serializers.ModelSerializer):
    """프로필 조회용 시리얼라이저."""

    followers_count = serializers.IntegerField(source='followers.count', read_only=True)
    following_count = serializers.IntegerField(source='following.count', read_only=True)
    is_following = serializers.SerializerMethodField()
    is_discord_linked = serializers.SerializerMethodField()
    discord_id = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = [
            'id',
            'username',
            'nickname',
            'bio',
            'preferred_tags',
            'role',
            'is_discord_linked',
            'discord_id',
            'followers_count',
            'following_count',
            'is_following',
            'date_joined',
        ]
        read_only_fields = ['id', 'username', 'role', 'date_joined']

    def _get_discord_account(self, obj):
        cache_attr = '_cached_discord_social_account'
        if not hasattr(obj, cache_attr):
            setattr(obj, cache_attr, obj.socialaccount_set.filter(provider='discord').first())
        return getattr(obj, cache_attr)

    def get_is_discord_linked(self, obj) -> bool:
        return self._get_discord_account(obj) is not None

    def get_discord_id(self, obj) -> str:
        account = self._get_discord_account(obj)
        return account.uid if account else ''

    def get_is_following(self, obj) -> bool:
        request = self.context.get('request')
        if not request or not request.user.is_authenticated:
            return False
        return obj.followers.filter(pk=request.user.pk).exists()
