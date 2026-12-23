import json

from django.db.models import F, Q
from django.shortcuts import get_object_or_404
from rest_framework import generics, status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny, IsAuthenticated, IsAuthenticatedOrReadOnly
from rest_framework.response import Response

from recommendations.models import UserActivityLog

from .access import visible_skills
from .models import Category, Skill, SkillBookmark, SkillLike
from .permissions import IsAuthorOrAdminOrReadOnly
from .serializers import (
    CategorySerializer,
    SkillCreateUpdateSerializer,
    SkillDetailSerializer,
    SkillListSerializer,
)


class CategoryListView(generics.ListAPIView):
    queryset = Category.objects.order_by('id')
    serializer_class = CategorySerializer
    permission_classes = [AllowAny]
    pagination_class = None


class SkillListCreateView(generics.ListCreateAPIView):
    permission_classes = [IsAuthenticatedOrReadOnly]

    def get_queryset(self):
        qs = (
            Skill.objects.select_related('category', 'author')
            .filter(status=Skill.STATUS_ACTIVE)
        )
        q = self.request.query_params.get('q', '').strip()
        if q:
            escaped_q = json.dumps(q, ensure_ascii=True).strip('"')
            qs = qs.filter(
                Q(name__icontains=q)
                | Q(description__icontains=q)
                | Q(tags__icontains=q)
                | Q(tags__icontains=escaped_q)
            )

        author = self.request.query_params.get('author', '').strip()
        mine = self.request.query_params.get('mine', '').strip().lower() == 'true'
        if mine and self.request.user.is_authenticated:
            qs = qs.filter(author=self.request.user)
        elif author:
            qs = qs.filter(author__username=author)
            if not (self.request.user.is_authenticated and self.request.user.username == author):
                qs = qs.filter(is_public=True)
        else:
            qs = qs.filter(is_public=True)

        category = self.request.query_params.get('category', '').strip()
        if category:
            qs = qs.filter(category__slug=category)

        risk = self.request.query_params.get('risk_level', '').strip()
        if risk:
            qs = qs.filter(risk_level=risk)

        executable = self.request.query_params.get('is_executable', '').strip().lower()
        if executable in ('true', 'false'):
            qs = qs.filter(is_executable=(executable == 'true'))

        ordering = self.request.query_params.get('ordering', '-created_at')
        allowed_ordering = {
            '-created_at',
            '-avg_rating',
            '-use_count',
            '-view_count',
        }
        return qs.order_by(ordering if ordering in allowed_ordering else '-created_at')

    def get_serializer_class(self):
        if self.request.method == 'POST':
            return SkillCreateUpdateSerializer
        return SkillListSerializer

    def perform_create(self, serializer):
        serializer.save(
            author=self.request.user,
            source_type=self.request.data.get('source_type', Skill.SOURCE_AI),
        )


class SkillDetailView(generics.RetrieveUpdateDestroyAPIView):
    permission_classes = [IsAuthorOrAdminOrReadOnly]

    def get_queryset(self):
        qs = Skill.objects.select_related('category', 'author')
        if self.request.user.is_authenticated:
            return qs.filter(Q(is_public=True) | Q(author=self.request.user))
        return qs.filter(is_public=True)

    def get_serializer_class(self):
        if self.request.method in ('PUT', 'PATCH'):
            return SkillCreateUpdateSerializer
        return SkillDetailSerializer

    def retrieve(self, request, *args, **kwargs):
        instance = self.get_object()
        Skill.objects.filter(pk=instance.pk).update(view_count=F('view_count') + 1)
        instance.refresh_from_db()
        if request.user.is_authenticated:
            UserActivityLog.objects.create(
                user=request.user,
                skill=instance,
                action_type=UserActivityLog.ACTION_VIEW,
            )
        serializer = self.get_serializer(instance)
        return Response(serializer.data)


def _toggle_skill_relation(request, pk: int, model, action_type: str, flag_name: str):
    skill = get_object_or_404(visible_skills(request.user), pk=pk)
    obj, created = model.objects.get_or_create(user=request.user, skill=skill)
    if not created:
        obj.delete()
        active = False
    else:
        active = True
        UserActivityLog.objects.create(
            user=request.user,
            skill=skill,
            action_type=action_type,
        )
    return Response({'skill_id': skill.id, flag_name: active}, status=status.HTTP_200_OK)


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def toggle_skill_like(request, pk: int):
    return _toggle_skill_relation(
        request,
        pk,
        SkillLike,
        UserActivityLog.ACTION_LIKE,
        'is_liked',
    )


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def toggle_skill_bookmark(request, pk: int):
    return _toggle_skill_relation(
        request,
        pk,
        SkillBookmark,
        UserActivityLog.ACTION_BOOKMARK,
        'is_bookmarked',
    )


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def publish_check(request):
    """커뮤니티 공개 전 검증 (규칙 1~7). 저장하지 않고 결과만 돌려줍니다."""
    from ai_engine.skill_validator import check_skill_for_publish

    skill = {
        'steps': request.data.get('steps'),
        'required_tools': request.data.get('required_tools', []),
        'risk_level': request.data.get('risk_level', ''),
    }
    return Response(check_skill_for_publish(skill), status=status.HTTP_200_OK)


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def publish_skill(request, pk: int):
    """비공개 Skill을 check_skill_for_publish 검증 통과 후 마켓에 공개 전환."""
    from ai_engine.skill_validator import check_skill_for_publish

    skill = get_object_or_404(Skill, pk=pk, status=Skill.STATUS_ACTIVE)
    is_admin = request.user.is_staff or getattr(request.user, 'role', '') == 'admin'
    if skill.author_id != request.user.id and not is_admin:
        return Response({'detail': '본인이 작성한 Skill만 공개할 수 있습니다.'}, status=status.HTTP_403_FORBIDDEN)

    pub = check_skill_for_publish(
        {
            'steps': skill.steps,
            'required_tools': skill.required_tools,
            'risk_level': skill.risk_level,
        }
    )
    if not pub['ok']:
        return Response(
            {
                'detail': '공개 전 보안·형식 검증을 통과하지 못했습니다.',
                'errors': pub['errors'],
            },
            status=status.HTTP_400_BAD_REQUEST,
        )

    fixed = pub['fixed_skill']
    skill.steps = fixed['steps']
    skill.required_tools = fixed['required_tools']
    skill.risk_level = fixed['risk_level']
    skill.is_executable = fixed['is_executable']
    skill.is_public = True
    skill.save(
        update_fields=[
            'steps',
            'required_tools',
            'risk_level',
            'is_executable',
            'is_public',
            'updated_at',
        ]
    )
    return Response(
        {
            'skill': SkillDetailSerializer(skill, context={'request': request}).data,
            'warnings': pub['warnings'],
        },
        status=status.HTTP_200_OK,
    )


@api_view(['GET'])
@permission_classes([AllowAny])
def review_summary(request, pk: int):
    """Skill 리뷰 요약 (키가 없으면 규칙 기반 요약)."""
    from django.conf import settings

    from ai_engine.review_summarizer import summarize_reviews

    skill = get_object_or_404(Skill, pk=pk, status=Skill.STATUS_ACTIVE)
    if not skill.is_public and (not request.user.is_authenticated or skill.author_id != request.user.id):
        return Response({'detail': '찾을 수 없는 Skill입니다.'}, status=status.HTTP_404_NOT_FOUND)
    reviews = list(skill.reviews.order_by('-created_at').values('rating', 'title', 'content')[:30])
    return Response(
        summarize_reviews(
            reviews,
            api_key=settings.OPENAI_API_KEY or settings.GMS_KEY,
            base_url=settings.OPENAI_BASE_URL or None,
        )
    )
