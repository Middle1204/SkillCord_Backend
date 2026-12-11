from django.contrib import admin

from .models import Category, Skill, SkillBookmark, SkillLike

admin.site.register(Category)
admin.site.register(Skill)
admin.site.register(SkillLike)
admin.site.register(SkillBookmark)
