from django.contrib import admin
from django.contrib.auth.admin import UserAdmin

from .models import User, UserFollow


@admin.register(User)
class CustomUserAdmin(UserAdmin):
    fieldsets = UserAdmin.fieldsets + (
        ('SkillCord Profile', {'fields': ('nickname', 'bio', 'preferred_tags', 'role')}),
    )
    list_display = ('username', 'nickname', 'role', 'is_active', 'date_joined')


admin.site.register(UserFollow)
