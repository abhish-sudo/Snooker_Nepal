import csv
import urllib.parse

from django.contrib import admin
from django.db import models
from django.http import HttpResponse
from django.urls import reverse
from django.utils.html import format_html

from utils.admin import upload_preview, upload_thumb

from .forms import normalize_nepal_mobile
from .models import Tournament, Registration


@admin.register(Tournament)
class TournamentAdmin(admin.ModelAdmin):
    list_display   = ['name', 'city', 'start_date', 'registration_deadline', 'status',
                      'registrations_link', 'spots_display', 'show_popup', 'popup_state', 'is_approved']
    list_filter    = ['status', 'is_approved', 'show_popup', 'city', 'category', 'format']
    list_editable  = ['is_approved', 'status', 'show_popup']
    search_fields  = ['name', 'city', 'venue_name']
    date_hierarchy = 'start_date'
    ordering       = ['start_date']
    actions        = ['approve_tournaments', 'popup_on', 'popup_off']

    fieldsets = (
        ('Basic Info', {
            'fields': ('name', 'format', 'category', 'status', 'is_approved')
        }),
        ('Registration popup', {
            'fields': ('show_popup',),
            'description': 'When ticked, every website visitor sees this tournament\'s registration '
                           'form as a popup (once per day). It switches off by itself after the '
                           'registration deadline or when the tournament is full.',
        }),
        ('Location & Dates', {
            'fields': ('city', 'venue_name', 'venue_map_link', 'is_coming_soon',
                       'start_date', 'end_date', 'registration_deadline')
        }),
        ('Details', {
            'fields': ('entry_fee', 'prize_money', 'max_players', 'contact_phone', 'poster', 'description')
        }),
    )

    @admin.display(description='Players')
    def registrations_link(self, obj):
        url = reverse('admin:tournaments_registration_changelist') + f'?tournament__id__exact={obj.pk}'
        return format_html('<a href="{}">{} registered →</a>', url, obj.registrations.count())

    @admin.display(description='Spots Left')
    def spots_display(self, obj):
        left = obj.spots_left()
        color = '#27ae60' if left > 5 else ('#e67e22' if left > 0 else '#e74c3c')
        return format_html(
            '<span style="color:{}; font-weight:600;">{} / {}</span>',
            color, left, obj.max_players
        )

    @admin.display(description='Popup now')
    def popup_state(self, obj):
        if not obj.show_popup:
            return '—'
        if obj.popup_active():
            return format_html('<span style="color:#27ae60;font-weight:600;">● Showing</span>')
        return format_html('<span style="color:#e67e22;font-weight:600;" title="Registration is closed, '
                           'full, not approved, or has no deadline">○ Not showing</span>')

    @admin.action(description='Approve selected tournaments')
    def approve_tournaments(self, request, queryset):
        updated = queryset.update(is_approved=True)
        self.message_user(request, f'{updated} tournament(s) approved.')

    @admin.action(description='Turn registration popup ON')
    def popup_on(self, request, queryset):
        updated = queryset.update(show_popup=True)
        self.message_user(request, f'Popup turned on for {updated} tournament(s).')

    @admin.action(description='Turn registration popup OFF')
    def popup_off(self, request, queryset):
        updated = queryset.update(show_popup=False)
        self.message_user(request, f'Popup turned off for {updated} tournament(s).')


class HasUploadFilter(admin.SimpleListFilter):
    title = 'uploads'
    parameter_name = 'uploads'

    def lookups(self, request, model_admin):
        return [('photo', 'Has player photo'), ('payment', 'Has payment proof'), ('none', 'No uploads')]

    def queryset(self, request, queryset):
        no_photo = models.Q(photo='') | models.Q(photo__isnull=True)
        no_payment = models.Q(payment_screenshot='') | models.Q(payment_screenshot__isnull=True)
        if self.value() == 'photo':
            return queryset.exclude(no_photo)
        if self.value() == 'payment':
            return queryset.exclude(no_payment)
        if self.value() == 'none':
            return queryset.filter(no_photo & no_payment)
        return queryset


@admin.register(Registration)
class RegistrationAdmin(admin.ModelAdmin):
    # Photos and payment proofs are private (R2). Previews here use signed links that expire
    # after an hour, and the admin is staff-only, so they never reach a public page.
    list_display        = ['photo_thumb', 'full_name', 'phone', 'club_or_hall', 'city', 'age',
                           'tournament', 'payment_thumb', 'is_paid', 'whatsapp_confirm_btn', 'registered_at']
    list_display_links  = ['photo_thumb', 'full_name']
    list_filter         = ['tournament', 'is_paid', HasUploadFilter, 'registered_at']
    date_hierarchy      = 'registered_at'
    list_editable       = ['is_paid']
    search_fields       = ['full_name', 'phone', 'club_or_hall', 'city']
    search_help_text    = 'Search by player name, phone number, club or hometown'
    list_select_related = ['tournament']
    ordering            = ['-registered_at']
    actions             = ['export_csv', 'mark_paid']
    list_per_page       = 50

    readonly_fields = ['photo_preview', 'payment_preview', 'whatsapp_confirm_btn', 'registered_at']
    fieldsets = (
        ('Player', {
            'fields': ('photo_preview', 'full_name', 'phone', 'club_or_hall', 'city', 'age', 'photo')
        }),
        ('Tournament & payment', {
            'fields': ('tournament', 'is_paid', 'payment_preview', 'payment_screenshot',
                       'whatsapp_confirm_btn', 'registered_at')
        }),
    )

    def get_search_results(self, request, queryset, search_term):
        # "+977 984-1234567", "09841234567" etc. all find the stored 9841234567.
        phone = normalize_nepal_mobile(search_term)
        if phone:
            search_term = phone
        return super().get_search_results(request, queryset, search_term)

    @admin.display(description='Photo')
    def photo_thumb(self, obj):
        return upload_thumb(obj.photo, fallback_text=obj.full_name or '?')

    @admin.display(description='Payment')
    def payment_thumb(self, obj):
        if not obj.payment_screenshot:
            return '—'
        return upload_thumb(obj.payment_screenshot, size=34, round_=False)

    @admin.display(description='Photo')
    def photo_preview(self, obj):
        return upload_preview(obj.photo if obj else None, empty_text='No photo', max_height=260)

    @admin.display(description='Payment proof')
    def payment_preview(self, obj):
        return upload_preview(obj.payment_screenshot if obj else None, empty_text='No payment proof', max_height=420)

    @admin.display(description='Notify Player')
    def whatsapp_confirm_btn(self, obj):
        if not obj or not obj.pk:
            return '—'
        t = obj.tournament
        lines = [
            '✅ Registration Successful!',
            '',
            f'Hello {obj.full_name},',
            f'You are registered for *{t.name}*.',
            '',
            f'👤 Name: {obj.full_name}',
            f'🏠 Club: {obj.club_or_hall}',
            f'📍 Hometown: {obj.city}',
            f'🏟 Venue: {t.venue_name}, {t.city}',
        ]
        if t.start_date:
            lines.append(f'📅 Starts: {t.start_date:%b %d, %Y}')
        if t.entry_fee > 0:
            lines.append(f'💵 Entry fee: NPR {t.entry_fee:.0f} — {"Paid ✓" if obj.is_paid else "Not paid yet"}')
        lines += ['', f'📱 Contact: +977 {t.contact_phone}', '', 'Good luck! 🎱', '— Snooker Nepal']
        wa_url = f'https://wa.me/977{obj.phone}?text={urllib.parse.quote(chr(10).join(lines))}'
        return format_html(
            '<a href="{}" target="_blank" rel="noopener" style="'
            'background:#25D366; color:white; padding:6px 12px; '
            'border-radius:4px; font-size:12px; font-weight:600; '
            'text-decoration:none; white-space:nowrap;">'
            '💬 Send WhatsApp</a>',
            wa_url
        )

    @admin.action(description='Mark selected as paid')
    def mark_paid(self, request, queryset):
        updated = queryset.update(is_paid=True)
        self.message_user(
            request,
            f'{updated} registration(s) marked as paid. '
            f'Click the WhatsApp button next to each to notify them.'
        )

    @admin.action(description='Export selected to CSV (Excel)')
    def export_csv(self, request, queryset):
        response = HttpResponse(content_type='text/csv; charset=utf-8')
        response['Content-Disposition'] = 'attachment; filename="registrations.csv"'
        response.write('﻿')  # BOM so Excel shows Nepali text correctly
        writer = csv.writer(response)
        writer.writerow(['Name', 'WhatsApp', 'Club', 'Hometown', 'Age', 'Tournament',
                         'Paid', 'Photo', 'Admin link (staff only)', 'Registered At'])
        for r in queryset.select_related('tournament'):
            writer.writerow([
                r.full_name, r.phone, r.club_or_hall, r.city, r.age,
                r.tournament.name,
                'Yes' if r.is_paid else 'No',
                # Photos are private; signed links would expire, so link to the admin page instead.
                'Yes' if r.photo else 'No',
                request.build_absolute_uri(reverse('admin:tournaments_registration_change', args=[r.pk])),
                r.registered_at.strftime('%Y-%m-%d %H:%M'),
            ])
        return response
