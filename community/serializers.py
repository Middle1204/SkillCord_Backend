from rest_framework import serializers

from accounts.serializers import UserPublicSerializer

from .models import Comment, Review


class CommentSerializer(serializers.ModelSerializer):
    author = UserPublicSerializer(read_only=True)

    class Meta:
        model = Comment
        fields = ['id', 'review', 'author', 'content', 'created_at']
        read_only_fields = ['id', 'review', 'author', 'created_at']


class ReviewSerializer(serializers.ModelSerializer):
    author = UserPublicSerializer(read_only=True)
    likes_count = serializers.IntegerField(source='likes.count', read_only=True)
    comments_count = serializers.IntegerField(source='comments.count', read_only=True)
    is_liked = serializers.SerializerMethodField()

    class Meta:
        model = Review
        fields = [
            'id',
            'skill',
            'author',
            'title',
            'content',
            'rating',
            'likes_count',
            'comments_count',
            'is_liked',
            'created_at',
            'updated_at',
        ]
        read_only_fields = ['id', 'skill', 'author', 'created_at', 'updated_at']

    def get_is_liked(self, obj: Review) -> bool:
        request = self.context.get('request')
        if not request or not request.user.is_authenticated:
            return False
        return obj.likes.filter(pk=request.user.pk).exists()
