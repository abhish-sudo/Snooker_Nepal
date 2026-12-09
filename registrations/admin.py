from django import forms
from django.contrib import admin, messages
from django.shortcuts import render

from .messaging import send_custom_text, send_payment_link, send_welcome
from .models import Registration, WhatsAppMessage


class WhatsAppMessageInline(admin.TabularInline):
    model = WhatsAppMessage
    extra = 0
    can_delete = False
    readonly_fields = ["created_at", "kind", "status", "content", "error", "wa_message_id"]
    fields = readonly_fields

    def has_add_permission(self, request, obj=None):
        return False


class CustomMessageForm(forms.Form):
    text = forms.CharField(widget=forms.Textarea(attrs={"rows": 4, "cols": 60}))


def _report(modeladmin, request, results, label):
    sent = sum(1 for m in results if m.status == WhatsAppMessage.STATUS_SENT)
    failed = len(results) - sent
    if sent:
        modeladmin.message_user(request, f"{label}: sent to {sent} people.", messages.SUCCESS)
    if failed:
        modeladmin.message_user(request, f"{label}: {failed} failed. Open a registration to see the error.", messages.ERROR)


@admin.register(Registration)
class RegistrationAdmin(admin.ModelAdmin):
    list_display = ["name", "display_number", "status", "created_at", "last_message"]
    list_filter = ["status", "created_at"]
    search_fields = ["name", "whatsapp_number"]
    list_editable = ["status"]
    inlines = [WhatsAppMessageInline]
    actions = ["action_send_payment_link", "action_resend_welcome", "action_send_custom", "action_mark_paid"]

    @admin.display(description="Last message")
    def last_message(self, obj):
        m = obj.messages.first()
        return f"{m.kind} ({m.status})" if m else "-"

    @admin.action(description="Send payment link on WhatsApp")
    def action_send_payment_link(self, request, queryset):
        _report(self, request, [send_payment_link(r) for r in queryset], "Payment link")

    @admin.action(description="Resend welcome message")
    def action_resend_welcome(self, request, queryset):
        _report(self, request, [send_welcome(r) for r in queryset], "Welcome")

    @admin.action(description="Mark as paid")
    def action_mark_paid(self, request, queryset):
        n = queryset.update(status=Registration.STATUS_PAID)
        self.message_user(request, f"{n} marked as paid.", messages.SUCCESS)

    @admin.action(description="Send custom text (only if they messaged you in last 24h)")
    def action_send_custom(self, request, queryset):
        if "apply" in request.POST:
            form = CustomMessageForm(request.POST)
            if form.is_valid():
                text = form.cleaned_data["text"]
                _report(self, request, [send_custom_text(r, text) for r in queryset], "Custom message")
                return None
        else:
            form = CustomMessageForm()
        return render(request, "registrations/admin_custom_message.html", {
            "form": form, "queryset": queryset, "opts": self.model._meta,
            "action_checkbox_name": admin.helpers.ACTION_CHECKBOX_NAME,
        })


@admin.register(WhatsAppMessage)
class WhatsAppMessageAdmin(admin.ModelAdmin):
    list_display = ["created_at", "registration", "kind", "status"]
    list_filter = ["status", "kind"]
    search_fields = ["registration__name", "registration__whatsapp_number"]
    readonly_fields = [f.name for f in WhatsAppMessage._meta.fields]
