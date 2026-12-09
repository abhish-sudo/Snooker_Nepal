from django.db import models


class Registration(models.Model):
    STATUS_PENDING = "pending"
    STATUS_PAID = "paid"
    STATUS_CANCELLED = "cancelled"
    STATUS_CHOICES = [
        (STATUS_PENDING, "Pending payment"),
        (STATUS_PAID, "Paid"),
        (STATUS_CANCELLED, "Cancelled"),
    ]

    name = models.CharField(max_length=100)
    # Stored as digits with country code, e.g. 9779812345678 (format WhatsApp API expects)
    whatsapp_number = models.CharField(max_length=20, unique=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default=STATUS_PENDING)
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.name} (+{self.whatsapp_number})"

    @property
    def display_number(self):
        return f"+{self.whatsapp_number}"


class WhatsAppMessage(models.Model):
    """Log of every message we tried to send, so you can see what failed in the admin."""
    STATUS_SENT = "sent"
    STATUS_FAILED = "failed"

    registration = models.ForeignKey(Registration, on_delete=models.CASCADE, related_name="messages")
    kind = models.CharField(max_length=50)  # e.g. "welcome", "payment_link", "custom"
    content = models.TextField(blank=True)
    status = models.CharField(max_length=10, choices=[(STATUS_SENT, "Sent"), (STATUS_FAILED, "Failed")])
    wa_message_id = models.CharField(max_length=100, blank=True)
    error = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.kind} -> {self.registration} [{self.status}]"
