"""One-time update of the Master N Maker All Nepal Open details on every server.

Deadline 15 Jan 2027, entry fee NPR 3,300, prize pool NPR 10,10,000.
Does nothing if the tournament doesn't exist; reversing it changes nothing.
"""
from datetime import date
from decimal import Decimal

from django.db import migrations

NAME = 'Master N Maker All Nepal Open 15-Red Snooker Championship'


def update_details(apps, schema_editor):
    Tournament = apps.get_model('tournaments', 'Tournament')
    for t in Tournament.objects.filter(name=NAME):
        t.registration_deadline = date(2027, 1, 15)
        t.entry_fee = Decimal('3300')
        t.prize_money = Decimal('1010000')
        t.description = (t.description or '').replace(
            'ENTRY FEE: NPR 3,000', 'ENTRY FEE: NPR 3,300'
        ).replace(
            'PRIZE MONEY (total NPR 10,05,000)', 'PRIZE MONEY (total NPR 10,10,000)'
        )
        t.save(update_fields=['registration_deadline', 'entry_fee', 'prize_money', 'description'])


class Migration(migrations.Migration):
    dependencies = [('tournaments', '0004_registration_popup_photo_hometown')]
    operations = [migrations.RunPython(update_details, migrations.RunPython.noop)]
