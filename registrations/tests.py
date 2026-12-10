from unittest import mock

from django import forms
from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.urls import reverse

from .forms import normalize_nepal_number
from .models import Registration, WhatsAppMessage
from .whatsapp import WhatsAppError

# Pages now extend the site's base.html, whose {% static %} tags need a collectstatic
# manifest under the project's ManifestStaticFilesStorage. Tests use plain storage
# instead (same approach as tournaments/tests.py).
PLAIN_STATIC_STORAGE = {
    "default": {"BACKEND": "django.core.files.storage.InMemoryStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}


class NumberTests(TestCase):
    def test_valid_formats(self):
        for raw in ["9812345678", "98-1234-5678", "+977 9812345678", "009779812345678", "9779812345678", "9712345678"]:
            self.assertEqual(normalize_nepal_number(raw)[:3], "977", raw)
            self.assertEqual(len(normalize_nepal_number(raw)), 13, raw)

    def test_invalid(self):
        for raw in ["", "12345", "9612345678", "981234567", "+91 9812345678"]:
            with self.assertRaises(forms.ValidationError, msg=raw):
                normalize_nepal_number(raw)


@override_settings(WHATSAPP_TOKEN="", WHATSAPP_PHONE_NUMBER_ID="")
@override_settings(STORAGES=PLAIN_STATIC_STORAGE)
class RegisterViewTests(TestCase):
    def test_register_sends_welcome_in_dev_mode(self):
        r = self.client.post(reverse("registrations:register"), {"name": " Ram  Thapa ", "whatsapp_number": "+977-981-234-5678"})
        self.assertRedirects(r, reverse("registrations:thanks"))
        reg = Registration.objects.get()
        self.assertEqual(reg.name, "Ram Thapa")
        self.assertEqual(reg.whatsapp_number, "9779812345678")
        self.assertEqual(reg.messages.get().status, WhatsAppMessage.STATUS_SENT)

    def test_duplicate_number(self):
        Registration.objects.create(name="A", whatsapp_number="9779812345678")
        r = self.client.post(reverse("registrations:register"), {"name": "B", "whatsapp_number": "9812345678"})
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "already registered")

    def test_whatsapp_failure_does_not_break_registration(self):
        with mock.patch("registrations.messaging.send_template", side_effect=WhatsAppError("boom")):
            r = self.client.post(reverse("registrations:register"), {"name": "Sita", "whatsapp_number": "9801234567"})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(Registration.objects.get().messages.get().status, WhatsAppMessage.STATUS_FAILED)

    @override_settings(WHATSAPP_BUSINESS_NUMBER="")
    def test_thanks_page(self):
        self.client.post(reverse("registrations:register"), {"name": "Hari", "whatsapp_number": "9801234567"})
        r = self.client.get(reverse("registrations:thanks"))
        self.assertContains(r, "Hari")
        self.assertNotContains(r, "wa.me")  # no business number configured -> no button

    @override_settings(WHATSAPP_BUSINESS_NUMBER="+977 980-0000000")
    def test_thanks_page_whatsapp_button(self):
        self.client.post(reverse("registrations:register"), {"name": "Hari Bahadur", "whatsapp_number": "9801234567"})
        r = self.client.get(reverse("registrations:thanks"))
        self.assertContains(r, "https://wa.me/9779800000000?text=Hi%20Snooker%20Nepal%2C%20I%27m%20Hari%20Bahadur.")
        # refresh keeps working
        self.assertEqual(self.client.get(reverse("registrations:thanks")).status_code, 200)


@override_settings(WHATSAPP_TOKEN="tok", WHATSAPP_PHONE_NUMBER_ID="123", PAYMENT_LINK_URL="https://pay.example/x", REGISTRATION_FEE="500")
@override_settings(STORAGES=PLAIN_STATIC_STORAGE)
class AdminActionTests(TestCase):
    def setUp(self):
        User.objects.create_superuser("admin", "a@a.com", "pw")
        self.client.login(username="admin", password="pw")
        self.reg = Registration.objects.create(name="Gita", whatsapp_number="9779812345678")

    def test_payment_link_action_payload(self):
        with mock.patch("registrations.whatsapp.urllib.request.urlopen") as urlopen:
            urlopen.return_value.__enter__.return_value.read.return_value = b'{"messages":[{"id":"wamid.1"}]}'
            self.client.post(reverse("admin:registrations_registration_changelist"),
                             {"action": "action_send_payment_link", "_selected_action": [self.reg.pk]})
            req = urlopen.call_args[0][0]
        import json
        body = json.loads(req.data)
        self.assertIn("/123/messages", req.full_url)
        self.assertEqual(body["to"], "9779812345678")
        self.assertEqual(body["template"]["name"], "payment_request")
        self.assertEqual([p["text"] for p in body["template"]["components"][0]["parameters"]],
                         ["Gita", "500", "https://pay.example/x"])
        self.assertEqual(self.reg.messages.get().wa_message_id, "wamid.1")

    def test_custom_message_flow(self):
        url = reverse("admin:registrations_registration_changelist")
        r = self.client.post(url, {"action": "action_send_custom", "_selected_action": [self.reg.pk]})
        self.assertContains(r, "Send WhatsApp text")
        with mock.patch("registrations.whatsapp.urllib.request.urlopen") as urlopen:
            urlopen.return_value.__enter__.return_value.read.return_value = b'{"messages":[{"id":"wamid.2"}]}'
            self.client.post(url, {"action": "action_send_custom", "_selected_action": [self.reg.pk], "apply": "1", "text": "Hello"})
        self.assertEqual(self.reg.messages.get().kind, "custom")
