"""누가 어떤 Skill을 볼 수 있는지 정하는 곳. 공개 Skill이거나 본인이 만든 Skill만 볼 수 있다."""
from django.db.models import Q

from .models import Skill


def visible_skills(user):
    """user가 볼 수 있는 활성 Skill. 비공개 Skill은 작성자에게만 보인다."""
    condition = Q(is_public=True)
    if user.is_authenticated:
        condition |= Q(author=user)
    return Skill.objects.filter(condition, status=Skill.STATUS_ACTIVE)
