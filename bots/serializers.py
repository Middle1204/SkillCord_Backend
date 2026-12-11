from rest_framework import serializers

from skills.serializers import SkillListSerializer

from .crypto import encrypt_bot_token, mask_bot_token
from .models import Bot, BotInstalledSkill


class BotInstalledSkillSerializer(serializers.ModelSerializer):
    skill = SkillListSerializer(read_only=True)

    class Meta:
        model = BotInstalledSkill
        fields = ['id', 'skill', 'is_enabled', 'custom_config', 'installed_at']


class BotSerializer(serializers.ModelSerializer):
    """봇 조회용 시리얼라이저 (Write-Only 토큰 정책: 원본/암호문 미반환)."""

    has_token = serializers.SerializerMethodField()
    skill_installations = BotInstalledSkillSerializer(many=True, read_only=True)

    class Meta:
        model = Bot
        fields = [
            'id',
            'name',
            'guild_id',
            'has_token',
            'token_preview',
            'is_active',
            'connection_status',
            'skill_installations',
            'created_at',
            'updated_at',
        ]

    def get_has_token(self, obj: Bot) -> bool:
        return bool(obj.encrypted_bot_token)


class BotUpsertSerializer(serializers.ModelSerializer):
    """봇 등록/수정용 시리얼라이저 (bot_token은 write_only로 암호화 저장)."""

    bot_token = serializers.CharField(
        write_only=True,
        required=False,
        allow_blank=True,
    )

    class Meta:
        model = Bot
        fields = ['name', 'guild_id', 'bot_token', 'is_active']

    def save(self, owner):
        raw_token = self.validated_data.pop('bot_token', None)
        bot, _ = Bot.objects.get_or_create(
            owner=owner,
            defaults={'name': self.validated_data.get('name', f'{owner.username} Bot')},
        )
        for attr, val in self.validated_data.items():
            setattr(bot, attr, val)

        if raw_token:
            bot.encrypted_bot_token = encrypt_bot_token(raw_token)
            bot.token_preview = mask_bot_token(raw_token)
            bot.connection_status = Bot.STATUS_CONNECTED

        bot.save()
        return bot


class BotSkillInstallSerializer(serializers.Serializer):
    skill_id = serializers.IntegerField()
    custom_config = serializers.JSONField(required=False, default=dict)


class BotSkillUpdateSerializer(serializers.ModelSerializer):
    class Meta:
        model = BotInstalledSkill
        fields = ['is_enabled', 'custom_config']
