from rest_framework import serializers

from accounts.serializers import UserPublicSerializer
from ai_engine.skill_validator import check_skill_for_publish, validate_skill

from .models import Category, Skill


class CategorySerializer(serializers.ModelSerializer):
    class Meta:
        model = Category
        fields = ['id', 'name', 'slug', 'description']


class SkillListSerializer(serializers.ModelSerializer):
    author = UserPublicSerializer(read_only=True)
    category = CategorySerializer(read_only=True)
    likes_count = serializers.IntegerField(source='likes.count', read_only=True)
    is_liked = serializers.SerializerMethodField()
    is_bookmarked = serializers.SerializerMethodField()

    class Meta:
        model = Skill
        fields = [
            'id',
            'name',
            'description',
            'tags',
            'category',
            'author',
            'risk_level',
            'source_type',
            'is_executable',
            'avg_rating',
            'view_count',
            'use_count',
            'likes_count',
            'is_liked',
            'is_bookmarked',
            'is_public',
            'created_at',
        ]

    def get_is_liked(self, obj) -> bool:
        request = self.context.get('request')
        if not request or not request.user.is_authenticated:
            return False
        return obj.likes.filter(pk=request.user.pk).exists()

    def get_is_bookmarked(self, obj) -> bool:
        request = self.context.get('request')
        if not request or not request.user.is_authenticated:
            return False
        return obj.bookmarks.filter(pk=request.user.pk).exists()


class SkillDetailSerializer(SkillListSerializer):
    class Meta(SkillListSerializer.Meta):
        fields = SkillListSerializer.Meta.fields + [
            'steps',
            'required_tools',
            'source_url',
            'status',
            'version',
            'updated_at',
        ]


class SkillCreateUpdateSerializer(serializers.ModelSerializer):
    """Skill 생성/수정 시 허용 Tool 화이트리스트와 risk_level을 서버에서 강제 검증."""

    category_id = serializers.PrimaryKeyRelatedField(
        queryset=Category.objects.all(),
        source='category',
    )

    class Meta:
        model = Skill
        fields = [
            'id',
            'category_id',
            'name',
            'description',
            'tags',
            'steps',
            'source_type',
            'source_url',
            'is_public',
        ]

    def validate(self, attrs):
        steps = attrs.get('steps', getattr(self.instance, 'steps', []))
        payload = {'steps': steps}
        result = validate_skill(payload)
        if not result.is_valid:
            raise serializers.ValidationError({'steps': result.errors})

        will_be_public = attrs.get(
            'is_public',
            getattr(self.instance, 'is_public', True),
        )
        if will_be_public:
            pub = check_skill_for_publish(
                {
                    'steps': payload['steps'],
                    'required_tools': result.required_tools,
                    'risk_level': result.risk_level,
                }
            )
            if not pub['ok']:
                raise serializers.ValidationError(
                    {'steps': [err['message'] for err in pub['errors']]}
                )
            fixed = pub['fixed_skill']
            attrs['steps'] = fixed['steps']
            attrs['required_tools'] = fixed['required_tools']
            attrs['risk_level'] = fixed['risk_level']
            attrs['is_executable'] = fixed['is_executable']
            return attrs

        attrs['steps'] = payload['steps']
        attrs['required_tools'] = result.required_tools
        attrs['risk_level'] = result.risk_level
        attrs['is_executable'] = result.is_executable
        return attrs
