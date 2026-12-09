import re

from django import forms

from .models import Registration


def normalize_nepal_number(raw):
    """
    Accepts: 9812345678, 98-1234-5678, +977 9812345678, 009779812345678, 9779812345678
    Returns: 9779812345678 (digits only, with country code) or raises ValidationError.
    Nepal mobile numbers are 10 digits starting with 97 or 98.
    """
    digits = re.sub(r"\D", "", raw or "")
    if digits.startswith("00"):
        digits = digits[2:]
    if digits.startswith("977") and len(digits) == 13:
        digits = digits[3:]
    if not re.fullmatch(r"9[78]\d{8}", digits):
        raise forms.ValidationError(
            "Please enter a valid Nepali mobile number, e.g. 98XXXXXXXX."
        )
    return "977" + digits


class RegistrationForm(forms.ModelForm):
    whatsapp_number = forms.CharField(
        label="WhatsApp number",
        max_length=20,
        widget=forms.TextInput(attrs={
            "placeholder": "98XXXXXXXX",
            "inputmode": "tel",
            "autocomplete": "tel",
        }),
    )

    class Meta:
        model = Registration
        fields = ["name", "whatsapp_number"]
        labels = {"name": "Full name"}
        widgets = {"name": forms.TextInput(attrs={"placeholder": "Your name", "autocomplete": "name"})}

    def clean_name(self):
        name = " ".join(self.cleaned_data["name"].split())
        if len(name) < 2:
            raise forms.ValidationError("Please enter your name.")
        return name

    def clean_whatsapp_number(self):
        number = normalize_nepal_number(self.cleaned_data["whatsapp_number"])
        if Registration.objects.filter(whatsapp_number=number).exists():
            raise forms.ValidationError(
                "This number is already registered. Check your WhatsApp for our messages."
            )
        return number
