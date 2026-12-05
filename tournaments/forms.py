import io
import os
import re

from django import forms
from django.core.files.base import ContentFile
from PIL import Image, ImageOps
from .models import Registration
from .models import Tournament


MAX_UPLOAD_MB = 15
MAX_IMAGE_SIDE = 1200


def shrink_image(upload):
    """Resize a phone photo to max 1200px and re-encode as JPEG.

    Phone cameras produce 5-10 MB images; this keeps uploads small for storage
    and for the admin page. Returns the original file if Pillow can't read it.
    """
    try:
        img = Image.open(upload)
        img = ImageOps.exif_transpose(img)
        img.thumbnail((MAX_IMAGE_SIDE, MAX_IMAGE_SIDE))
        if img.mode not in ('RGB', 'L'):
            img = img.convert('RGB')
        buf = io.BytesIO()
        img.save(buf, format='JPEG', quality=82, optimize=True)
    except Exception:
        upload.seek(0)
        return upload
    name = os.path.splitext(os.path.basename(upload.name))[0][:60] or 'photo'
    return ContentFile(buf.getvalue(), name=f'{name}.jpg')


def normalize_nepal_mobile(raw):
    """Return a 10-digit Nepali mobile number (98XXXXXXXX) or None.

    Accepts what people actually type: spaces, dashes, +977, 977, 0 prefix,
    and Nepali (Devanagari) digits.
    """
    raw = (raw or '').translate(str.maketrans('०१२३४५६७८९', '0123456789'))
    digits = re.sub(r'\D', '', raw)
    if digits.startswith('977') and len(digits) == 13:
        digits = digits[3:]
    elif digits.startswith('0') and len(digits) == 11:
        digits = digits[1:]
    if len(digits) == 10 and digits.startswith('9'):
        return digits
    return None


class RegistrationForm(forms.ModelForm):
    # Longer than the stored value: people type "+977 984-123-4567"; clean_phone
    # reduces it to the 10 digits that are saved.
    phone = forms.CharField(max_length=25, error_messages={'required': 'Please write your WhatsApp number.'})

    class Meta:
        model  = Registration
        fields = ['full_name', 'phone', 'club_or_hall', 'city', 'age', 'photo', 'payment_screenshot']
        error_messages = {
            'full_name': {'required': 'Please write your name.'},
            'phone':     {'required': 'Please write your WhatsApp number.'},
            'city':      {'required': 'Please write your hometown.'},
            'age':       {'required': 'Please write your age.',
                          'invalid':  'Please write your age in numbers, e.g. 24.'},
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Form starts empty; model.save() fills "Self" when left blank.
        self.fields['club_or_hall'].initial = ''
        self.fields['club_or_hall'].required = False

    def clean_full_name(self):
        name = ' '.join(self.cleaned_data.get('full_name', '').split())
        if len(name) < 2:
            raise forms.ValidationError('Please write your full name.')
        return name

    def clean_city(self):
        return ' '.join(self.cleaned_data.get('city', '').split())

    def clean_club_or_hall(self):
        club = ' '.join((self.cleaned_data.get('club_or_hall') or '').split())
        return club or Registration.DEFAULT_CLUB

    def clean_phone(self):
        phone = normalize_nepal_mobile(self.cleaned_data.get('phone'))
        if not phone:
            raise forms.ValidationError(
                'Please write a 10-digit mobile number, e.g. 9841234567.'
            )
        return phone

    def clean_age(self):
        age = self.cleaned_data.get('age')
        if age is not None and (age < 8 or age > 90):
            raise forms.ValidationError('Please write a correct age.')
        return age

    def _clean_image(self, field):
        f = self.cleaned_data.get(field)
        if not f or not hasattr(f, 'size'):
            return f
        if f.size > MAX_UPLOAD_MB * 1024 * 1024:
            raise forms.ValidationError(
                f'This photo is too big. Please choose one under {MAX_UPLOAD_MB} MB.'
            )
        return shrink_image(f)

    def clean_photo(self):
        return self._clean_image('photo')

    def clean_payment_screenshot(self):
        return self._clean_image('payment_screenshot')


class TournamentSubmitForm(forms.ModelForm):
    
    # Override date fields to make them not required at field level
    # clean() handles the required logic based on is_coming_soon
    start_date = forms.DateField(
        required=False,
        widget=forms.DateInput(attrs={'type': 'date', 'class': 'sub-input'})
    )
    end_date = forms.DateField(
        required=False,
        widget=forms.DateInput(attrs={'type': 'date', 'class': 'sub-input'})
    )
    registration_deadline = forms.DateField(
        required=False,
        widget=forms.DateInput(attrs={'type': 'date', 'class': 'sub-input'})
    )

    class Meta:
        model  = Tournament
        fields = [
            'name', 'format', 'category', 'city', 'venue_name',
            'venue_map_link', 'is_coming_soon',
            'start_date', 'end_date',
            'registration_deadline', 'entry_fee', 'prize_money',
            'max_players', 'contact_phone', 'poster', 'description'
        ]
        widgets = {
            'description': forms.Textarea(attrs={'rows': 4}),
            'venue_map_link': forms.URLInput(attrs={'placeholder': 'https://maps.google.com/...'}),
            'contact_phone': forms.TextInput(attrs={'placeholder': 'e.g. 9841XXXXXX'}),
            'name': forms.TextInput(attrs={'placeholder': 'e.g. Kathmandu Open 2025'}),
            'city': forms.TextInput(attrs={'placeholder': 'e.g. Kathmandu'}),
            'venue_name': forms.TextInput(attrs={'placeholder': 'e.g. City Snooker Club'}),
        }

    def clean(self):
        cleaned = super().clean()
        coming_soon = cleaned.get('is_coming_soon')

        if not coming_soon:
            for field in ['start_date', 'end_date', 'registration_deadline']:
                if not cleaned.get(field):
                    self.add_error(field, 'This field is required unless marked as Coming Soon.')
        return cleaned