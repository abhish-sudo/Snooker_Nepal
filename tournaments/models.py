from django.db import models
from django.utils import timezone

from utils.storage import get_private_storage
from utils.uploads import UUIDUploadTo, VisitorUploadField, register_upload_cleanup


class Tournament(models.Model):
    STATUS_CHOICES = [
        ('upcoming',  'Upcoming'),
        ('ongoing',   'Ongoing'),
        ('completed', 'Completed'),
    ]
    FORMAT_CHOICES = [
        ('open',         'Open'),
        ('ranking',      'Ranking'),
        ('invitational', 'Invitational'),
        ('club',         'Club Level'),
    ]
    CATEGORY_CHOICES = [
        ('open',      'Open'),
        ('u21',       'Under 21'),
        ('veterans',  'Veterans 40+'),
        ('ladies',    'Ladies'),
    ]

    name                  = models.CharField(max_length=200)
    format                = models.CharField(max_length=20, choices=FORMAT_CHOICES, default='open')
    category              = models.CharField(max_length=20, choices=CATEGORY_CHOICES, default='open')
    status                = models.CharField(max_length=20, choices=STATUS_CHOICES, default='upcoming')
    city                  = models.CharField(max_length=100)
    venue_name            = models.CharField(max_length=200)
    venue_map_link        = models.URLField(blank=True, help_text='Google Maps link to venue')
    start_date            = models.DateField(null=True, blank=True)
    end_date              = models.DateField(null=True, blank=True)
    registration_deadline = models.DateField(null=True, blank=True)
    entry_fee             = models.DecimalField(max_digits=8, decimal_places=2, default=0)
    prize_money           = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    description           = models.TextField(blank=True)
    # Shown publicly, so it stays on the default (Cloudinary) storage; still validated and compressed.
    poster                = VisitorUploadField(upload_to=UUIDUploadTo('tournaments/posters'), null=True, blank=True)
    contact_phone         = models.CharField(max_length=20, help_text='WhatsApp number (without +977)')
    max_players           = models.PositiveIntegerField(default=32)
    is_approved           = models.BooleanField(default=False)
    created_at            = models.DateTimeField(auto_now_add=True)
    is_coming_soon        = models.BooleanField(
                                default=False,
                                help_text='Tick if exact dates are not yet confirmed'
                            )
    show_popup            = models.BooleanField(
                                default=False,
                                verbose_name='Show registration popup',
                                help_text='Show this tournament\'s registration form as a popup to website '
                                          'visitors. It stops automatically after the registration deadline '
                                          'or when the tournament is full.'
                            )

    class Meta:
        ordering = ['start_date']

    def __str__(self):
        return self.name

    def spots_left(self):
        return max(0, self.max_players - self.registrations.count())

    def is_registration_open(self):
        # Open with a deadline set, even if playing dates are still "Coming Soon".
        if not self.registration_deadline:
            return False
        today = timezone.localdate()  # Nepal date (TIME_ZONE), not UTC
        return (
            self.status == 'upcoming'
            and today <= self.registration_deadline
            and self.spots_left() > 0
        )

    def popup_active(self):
        return self.show_popup and self.is_approved and self.is_registration_open()

    def registration_percentage(self):
        if self.max_players == 0:
            return 0
        taken = self.registrations.count()
        return min(100, int((taken / self.max_players) * 100))


class Registration(models.Model):
    DEFAULT_CLUB = 'Self'

    tournament         = models.ForeignKey(Tournament, on_delete=models.CASCADE, related_name='registrations')
    full_name          = models.CharField('Player name', max_length=100)
    phone              = models.CharField('WhatsApp number', max_length=15,
                                          help_text='10-digit Nepali mobile number')
    city               = models.CharField('Hometown', max_length=100)
    age                = models.PositiveIntegerField()
    club_or_hall       = models.CharField('Club', max_length=100, blank=True, default=DEFAULT_CLUB,
                                          help_text='Club the player represents. "Self" if none.')
    # Private: stored in the R2 bucket, only reachable through signed links (staff + the player).
    photo              = VisitorUploadField(
        storage=get_private_storage, upload_to=UUIDUploadTo('tournaments/players'),
        null=True, blank=True,
        help_text='Optional player photo'
    )
    payment_screenshot = VisitorUploadField(
        storage=get_private_storage, upload_to=UUIDUploadTo('tournaments/payments'), allow_pdf=True,
        null=True, blank=True,
        help_text='eSewa / Khalti screenshot or PDF receipt if entry fee applies'
    )
    registered_at      = models.DateTimeField(auto_now_add=True)
    is_paid            = models.BooleanField(default=False)

    class Meta:
        ordering = ['registered_at']
        unique_together = ['tournament', 'phone']

    def __str__(self):
        return f'{self.full_name} — {self.tournament.name}'

    def save(self, *args, **kwargs):
        self.club_or_hall = (self.club_or_hall or '').strip() or self.DEFAULT_CLUB
        super().save(*args, **kwargs)


# Remove the stored file from R2 when a registration is deleted or its file replaced.
register_upload_cleanup(Registration, 'photo', 'payment_screenshot')
