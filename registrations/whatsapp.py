"""
Send WhatsApp messages through Meta's official WhatsApp Cloud API.

Settings used (put them in settings.py, ideally read from environment variables):
    WHATSAPP_TOKEN            - permanent access token from Meta Business (System User token)
    WHATSAPP_PHONE_NUMBER_ID  - the "Phone number ID" shown in WhatsApp > API Setup
    WHATSAPP_API_VERSION      - Graph API version, e.g. "v22.0" (check developers.facebook.com for the latest)

If WHATSAPP_TOKEN is not set, messages are only printed to the log (DEV MODE),
so you can build and test the site without a Meta account.
"""
import json
import logging
import urllib.error
import urllib.request

from django.conf import settings

logger = logging.getLogger(__name__)


class WhatsAppError(Exception):
    pass


def _config():
    return {
        "token": getattr(settings, "WHATSAPP_TOKEN", ""),
        "phone_number_id": getattr(settings, "WHATSAPP_PHONE_NUMBER_ID", ""),
        "version": getattr(settings, "WHATSAPP_API_VERSION", "v22.0"),
    }


def _post(payload):
    cfg = _config()
    if not cfg["token"] or not cfg["phone_number_id"]:
        logger.warning("[WhatsApp DEV MODE] Would send: %s", json.dumps(payload, ensure_ascii=False))
        return {"messages": [{"id": "dev-mode"}]}

    url = f"https://graph.facebook.com/{cfg['version']}/{cfg['phone_number_id']}/messages"
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {cfg['token']}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="replace")
        raise WhatsAppError(f"HTTP {e.code}: {body}") from e
    except urllib.error.URLError as e:
        raise WhatsAppError(f"Network error: {e.reason}") from e


def send_template(to, template_name, params=None, language="en"):
    """
    Send a pre-approved template message. Business-initiated messages (welcome,
    payment reminders) MUST use templates approved in WhatsApp Manager.

    `params` fills {{1}}, {{2}}, ... in the template body, in order.
    """
    template = {"name": template_name, "language": {"code": language}}
    if params:
        template["components"] = [{
            "type": "body",
            "parameters": [{"type": "text", "text": str(p)} for p in params],
        }]
    payload = {
        "messaging_product": "whatsapp",
        "to": to,
        "type": "template",
        "template": template,
    }
    return _post(payload)


def send_text(to, text):
    """
    Send a free-form text message. Only works within 24 hours of the customer's
    last message to you (WhatsApp's "customer service window").
    """
    payload = {
        "messaging_product": "whatsapp",
        "to": to,
        "type": "text",
        "text": {"body": text, "preview_url": True},
    }
    return _post(payload)
