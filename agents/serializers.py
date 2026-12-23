from rest_framework import serializers


class PlanSkillRequestSerializer(serializers.Serializer):
    prompt = serializers.CharField(min_length=5, max_length=500)


class GenerateSkillRequestSerializer(serializers.Serializer):
    prompt = serializers.CharField(min_length=5, max_length=500)
    save_to_community = serializers.BooleanField(required=False, default=False)
    category_slug = serializers.CharField(required=False, allow_blank=True)
    approved_tools = serializers.ListField(
        child=serializers.CharField(max_length=60),
        required=False,
        default=list,
    )
