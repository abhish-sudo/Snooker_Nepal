"""
High-level messages for registrations. Edit template names and parameters here
to match the templates you create in WhatsApp Manager.

Sending never raises: failures are logged in WhatsAppMessage so a WhatsApp
problem can never break the registration form on your website.
"""
import logging

from django.conf import settings

from .models import WhatsAppMessage
from .whatsapp import WhatsAppError, send_template, send_text

logger = logging.getLogger(__name__)


def _record(registration, kind, content, func, *args, **kwargs):
    try:
        resp = func(*args, **kwargs)
        msg_id = (resp.get("messages") or [{}])[0].get("id", "")
        return WhatsAppMessage.objects.create(
            registration=registration, kind=kind, content=content,
            status=WhatsAppMessage.STATUS_SENT, wa_message_id=msg_id,
        )
    except WhatsAppError as e:
        logger.error("WhatsApp send failed for %s: %s", registration, e)
        return WhatsAppMessage.objects.create(
            registration=registration, kind=kind, content=content,
            status=WhatsAppMessage.STATUS_FAILED, error=str(e),
        )


def send_welcome(registration):
    """
    Template suggestion (name: registration_welcome, category: Utility):
      "Namaste {{1}}! Thanks for registering with Snooker Nepal.
       We'll send your payment details here on WhatsApp shortly."
    """
    template = getattr(settings, "WHATSAPP_WELCOME_TEMPLATE", "registration_welcome")
    return _record(
        registration, "welcome", f"template={template} params=[{registration.name}]",
        send_template, registration.whatsapp_number, template, [registration.name],
        language=getattr(settings, "WHATSAPP_TEMPLATE_LANGUAGE", "en"),
    )


def send_payment_link(registration, amount=None, link=None):
    """
    Template suggestion (name: payment_request, category: Utility):
      "Hi {{1}}, your registration fee is Rs. {{2}}.
       Pay here: {{3}}
       Reply to this message if you need help."
    """
    template = getattr(settings, "WHATSAPP_PAYMENT_TEMPLATE", "payment_request")
    amount = amount or getattr(settings, "REGISTRATION_FEE", "500")
    link = link or getattr(settings, "PAYMENT_LINK_URL", "")
    params = [registration.name, amount, link]
    return _record(
        registration, "payment_link", f"template={template} params={params}",
        send_template, registration.whatsapp_number, template, params,
        language=getattr(settings, "WHATSAPP_TEMPLATE_LANGUAGE", "en"),
    )


def send_custom_text(registration, text):
    """Free-form text. Only delivered if the person messaged you in the last 24 hours."""
    return _record(registration, "custom", text, send_text, registration.whatsapp_number, text)
