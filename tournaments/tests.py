import io
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from utils.testing import InMemoryPrivateStorageMixin

from .forms import normalize_nepal_mobile
from .models import Registration, Tournament

IN_MEMORY_STORAGE = {
    'default':     {'BACKEND': 'django.core.files.storage.InMemoryStorage'},
    'staticfiles': {'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'},
}


def make_tournament(**kw):
    today = timezone.now().date()
    data = dict(
        name='Pokhara Open', city='Pokhara', venue_name='Lakeside Club',
        start_date=today + timedelta(days=10), end_date=today + timedelta(days=12),
        registration_deadline=today + timedelta(days=5),
        contact_phone='9800000000', is_approved=True, show_popup=True,
    )
    data.update(kw)
    return Tournament.objects.create(**data)


def photo_file(size=(3000, 2000)):
    buf = io.BytesIO()
    Image.new('RGB', size, 'red').save(buf, format='PNG')
    return SimpleUploadedFile('me.png', buf.getvalue(), content_type='image/png')


VALID = {'full_name': '  Ram   Thapa ', 'phone': '+977 984-1234567', 'city': 'Pokhara', 'age': '24'}


class PhoneTests(TestCase):
    def test_normalize(self):
        for raw in ['9841234567', '+977 9841234567', '977-984-123-4567', '09841234567', '९८४१२३४५६७']:
            self.assertEqual(normalize_nepal_mobile(raw), '9841234567', raw)
        for raw in ['', '12345', '1841234567', '98412345678']:
            self.assertIsNone(normalize_nepal_mobile(raw), raw)


@override_settings(STORAGES=IN_MEMORY_STORAGE)
class RegistrationFlowTests(InMemoryPrivateStorageMixin, TestCase):
    def setUp(self):
        super().setUp()
        self.t = make_tournament()
        self.url = reverse('tournaments:detail', args=[self.t.pk])

    def test_register_defaults_club_to_self_and_redirects(self):
        r = self.client.post(self.url, VALID)
        self.assertRedirects(r, reverse('tournaments:success', args=[self.t.pk]))
        reg = Registration.objects.get()
        self.assertEqual((reg.full_name, reg.phone, reg.club_or_hall), ('Ram Thapa', '9841234567', 'Self'))
        page = self.client.get(reverse('tournaments:success', args=[self.t.pk]))
        self.assertContains(page, "<h1>You're registered", html=False)
        self.assertContains(page, 'Self')

    def test_club_kept_when_given(self):
        self.client.post(self.url, {**VALID, 'club_or_hall': 'Lakeside Club'})
        self.assertEqual(Registration.objects.get().club_or_hall, 'Lakeside Club')

    def test_photo_optional_and_shrunk(self):
        self.client.post(self.url, {**VALID, 'photo': photo_file()})
        reg = Registration.objects.get()
        self.assertRegex(reg.photo.name, r'^tournaments/players/\d{4}/\d{2}/[0-9a-f]{32}\.webp$')
        self.assertTrue(self.private_storage.exists(reg.photo.name))
        with Image.open(reg.photo) as img:
            self.assertEqual(img.format, 'WEBP')
            self.assertLessEqual(max(img.size), 1920)

    def test_duplicate_phone_rejected(self):
        self.client.post(self.url, VALID)
        r = self.client.post(self.url, {**VALID, 'phone': '9841234567'})
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'already registered')
        self.assertEqual(Registration.objects.count(), 1)

    def test_bad_phone_shows_error(self):
        r = self.client.post(self.url, {**VALID, 'phone': '12345'})
        self.assertContains(r, '10-digit mobile number')
        self.assertFalse(Registration.objects.exists())

    def test_closed_after_deadline(self):
        self.t.registration_deadline = timezone.now().date() - timedelta(days=1)
        self.t.save()
        self.client.post(self.url, VALID)
        self.assertFalse(Registration.objects.exists())

    def test_open_while_dates_coming_soon(self):
        self.t.is_coming_soon = True
        self.t.start_date = self.t.end_date = None
        self.t.save()
        self.client.post(self.url, VALID)
        self.assertTrue(Registration.objects.exists())

    def test_success_page_needs_session(self):
        r = self.client.get(reverse('tournaments:success', args=[self.t.pk]))
        self.assertRedirects(r, self.url)


@override_settings(STORAGES=IN_MEMORY_STORAGE)
class PopupTests(TestCase):
    def test_popup_shown_on_other_pages(self):
        t = make_tournament()
        r = self.client.get(reverse('tournaments:list'))
        self.assertEqual(r.context['popup_tournament'], t)
        self.assertContains(r, 'id="regPop"')

    def test_popup_hidden_on_own_detail_page(self):
        t = make_tournament()
        r = self.client.get(reverse('tournaments:detail', args=[t.pk]))
        self.assertNotContains(r, 'id="regPop"')
        self.assertContains(r, 'class="reg-form"')

    def test_popup_off_when_switched_off(self):
        make_tournament(show_popup=False)
        r = self.client.get(reverse('tournaments:list'))
        self.assertNotContains(r, 'id="regPop"')

    def test_popup_turns_off_after_deadline(self):
        make_tournament(registration_deadline=timezone.now().date() - timedelta(days=1))
        r = self.client.get(reverse('tournaments:list'))
        self.assertNotContains(r, 'id="regPop"')

    def test_popup_turns_off_when_full(self):
        t = make_tournament(max_players=1)
        Registration.objects.create(tournament=t, full_name='A', phone='9811111111', city='X', age=20)
        r = self.client.get(reverse('tournaments:list'))
        self.assertNotContains(r, 'id="regPop"')


@override_settings(STORAGES=IN_MEMORY_STORAGE)
class AdminSearchTests(TestCase):
    def test_search_by_formatted_phone_and_name(self):
        admin = get_user_model().objects.create_superuser('boss', 'boss@example.com', 'pw')
        self.client.force_login(admin)
        t = make_tournament()
        Registration.objects.create(tournament=t, full_name='Hari Gurung', phone='9841234567', city='X', age=20)
        Registration.objects.create(tournament=t, full_name='Sita Rai', phone='9800000001', city='Y', age=22)
        url = reverse('admin:tournaments_registration_changelist')
        r = self.client.get(url, {'q': '+977 984-123-4567'})
        self.assertContains(r, 'Hari Gurung')
        self.assertNotContains(r, 'Sita Rai')
        r = self.client.get(url, {'q': 'sita'})
        self.assertContains(r, 'Sita Rai')
        self.assertNotContains(r, 'Hari Gurung')
