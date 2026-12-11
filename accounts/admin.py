from django.contrib import admin

from utils.admin import upload_preview, upload_thumb

from .models import UserProfile


@admin.register(UserProfile)
class UserProfileAdmin(admin.ModelAdmin):
    # Profile photos are private (R2): previews use signed links that expire after an hour.
    list_display = ['avatar_thumb', 'user', 'user_email', 'phone', 'city']
    list_display_links = ['avatar_thumb', 'user']
    search_fields = ['user__username', 'user__email', 'user__first_name', 'user__last_name', 'phone', 'city']
    list_select_related = ['user']
    readonly_fields = ['avatar_preview']
    fields = ['user', 'phone', 'address', 'city', 'avatar_preview', 'avatar']
    raw_id_fields = ['user']

    @admin.display(description='Photo')
    def avatar_thumb(self, obj):
        return upload_thumb(obj.avatar, fallback_text=obj.user.get_username())

    @admin.display(description='Email', ordering='user__email')
    def user_email(self, obj):
        return obj.user.email

    @admin.display(description='Current photo')
    def avatar_preview(self, obj):
        return upload_preview(obj.avatar if obj else None, empty_text='No photo')
