from django.contrib import admin

from .models import Comment, Review, ReviewLike

admin.site.register(Review)
admin.site.register(ReviewLike)
admin.site.register(Comment)
