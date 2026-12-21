from rest_framework import serializers


class SurveyRecommendationSerializer(serializers.Serializer):
    purpose = serializers.CharField(max_length=100, required=False, allow_blank=True, default='')
    server_size = serializers.ChoiceField(
        choices=['small', 'medium', 'large'],
        required=False,
        default='small',
    )
    preferred_categories = serializers.ListField(
        child=serializers.CharField(max_length=50),
        required=False,
        default=list,
    )
    exclude_high_risk = serializers.BooleanField(required=False, default=False)
