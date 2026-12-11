from rest_framework import serializers


class GenerateSkillRequestSerializer(serializers.Serializer):
    prompt = serializers.CharField(min_length=5, max_length=500)
    save_to_community = serializers.BooleanField(required=False, default=False)
    category_slug = serializers.CharField(required=False, allow_blank=True)
