from rest_framework import serializers

from skills.serializers import SkillListSerializer

from .crypto import encrypt_bot_token, mask_bot_token
from .discord_runtime import bot_manager
from .executor import sanitize_command_name
from .models import Bot, BotExecutionLog, BotInstalledSkill


class BotInstalledSkillSerializer(serializers.ModelSerializer):
    skill = SkillListSerializer(read_only=True)
    effective_command_name = serializers.SerializerMethodField()

    class Meta:
        model = BotInstalledSkill
        fields = [
            'id',
            'skill',
            'is_enabled',
            'command_name',
            'effective_command_name',
            'custom_config',
            'installed_at',
        ]

    def get_effective_command_name(self, obj: BotInstalledSkill) -> str:
        return sanitize_command_name(
            obj.command_name or obj.skill.name,
            fallback_id=obj.skill_id,
        )


class BotSerializer(serializers.ModelSerializer):
    """봇 조회용 시리얼라이저 (Write-Only 토큰 정책: 원본/암호문 미반환)."""

    has_token = serializers.SerializerMethodField()
    skill_installations = BotInstalledSkillSerializer(many=True, read_only=True)
    runtime = serializers.SerializerMethodField()

    class Meta:
        model = Bot
        fields = [
            'id',
            'name',
            'guild_id',
            'discord_user_id',
            'discord_username',
            'owner_discord_id',
            'has_token',
            'token_preview',
            'is_active',
            'connection_status',
            'last_error',
            'runtime',
            'skill_installations',
            'created_at',
            'updated_at',
        ]

    def get_has_token(self, obj: Bot) -> bool:
        return bool(obj.encrypted_bot_token)

    def get_runtime(self, obj: Bot) -> dict:
        return bot_manager.get_status(obj.id)


class BotUpsertSerializer(serializers.ModelSerializer):
    """봇 등록/수정용 시리얼라이저 (bot_token은 write_only로 암호화 저장)."""

    bot_token = serializers.CharField(
        write_only=True,
        required=False,
        allow_blank=True,
    )

    class Meta:
        model = Bot
        fields = ['name', 'guild_id', 'owner_discord_id', 'bot_token', 'is_active']

    def validate_bot_token(self, value: str) -> str:
        cleaned = (value or '').strip()
        if not cleaned:
            return ''
        parts = cleaned.split('.')
        if len(parts) != 3 or not all(parts):
            raise serializers.ValidationError(
                '봇 토큰 형식이 올바르지 않습니다. Discord Developer Portal → 봇(Bot) 탭의 "토큰 초기화(Reset Token)"로 받은 값을 넣어 주세요.'
            )
        return cleaned

    def save(self, owner):
        raw_token = self.validated_data.pop('bot_token', None)
        bot, _ = Bot.objects.get_or_create(
            owner=owner,
            defaults={'name': self.validated_data.get('name', f'{owner.username} Bot')},
        )
        for attr, val in self.validated_data.items():
            setattr(bot, attr, val)

        # 설정을 새로 저장하면 이전 연결 오류 문구는 초기화
        bot.last_error = ''

        if raw_token:
            bot.encrypted_bot_token = encrypt_bot_token(raw_token)
            bot.token_preview = mask_bot_token(raw_token)
            if not bot_manager.get_status(bot.id).get('is_running'):
                bot.connection_status = Bot.STATUS_DISCONNECTED

        bot.save()
        return bot


class BotSkillInstallSerializer(serializers.Serializer):
    skill_id = serializers.IntegerField()
    command_name = serializers.CharField(max_length=32, required=False, allow_blank=True, default='')
    custom_config = serializers.JSONField(required=False, default=dict)


class BotSkillUpdateSerializer(serializers.ModelSerializer):
    class Meta:
        model = BotInstalledSkill
        fields = ['is_enabled', 'command_name', 'custom_config']

    def validate_command_name(self, value: str) -> str:
        if not value or not value.strip():
            return ''
        return sanitize_command_name(value)


class BotExecutionLogSerializer(serializers.ModelSerializer):
    class Meta:
        model = BotExecutionLog
        fields = [
            'id',
            'skill',
            'skill_name',
            'trigger_source',
            'guild_id',
            'channel_id',
            'actor_name',
            'status',
            'requires_approval',
            'summary',
            'step_results',
            'created_at',
        ]
