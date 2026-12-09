from urllib.parse import quote

from django.conf import settings
from django.shortcuts import redirect, render

from .forms import RegistrationForm
from .messaging import send_welcome


def register(request):
    if request.method == "POST":
        form = RegistrationForm(request.POST)
        if form.is_valid():
            registration = form.save()
            send_welcome(registration)  # never raises; failures are logged in admin
            request.session["registered_name"] = registration.name
            return redirect("registrations:thanks")
    else:
        form = RegistrationForm()
    return render(request, "registrations/register.html", {"form": form})


def whatsapp_chat_link(name):
    """
    wa.me link that opens WhatsApp with a pre-filled message to your business number.
    When the customer sends it, WhatsApp's 24-hour customer service window opens,
    so the utility templates you send them during that window are free.
    """
    number = "".join(c for c in getattr(settings, "WHATSAPP_BUSINESS_NUMBER", "") if c.isdigit())
    if not number:
        return ""
    template = getattr(
        settings, "WHATSAPP_PREFILL_TEXT",
        "Hi Snooker Nepal, I'm {name}. I just registered on your website.",
    )
    return f"https://wa.me/{number}?text={quote(template.format(name=name))}"


def thanks(request):
    name = request.session.get("registered_name")
    if not name:
        return redirect("registrations:register")
    return render(request, "registrations/thanks.html", {
        "name": name,
        "wa_link": whatsapp_chat_link(name),
    })
