"""One-time update: the All Nepal Open organiser number is now +977 9740881222."""
from django.db import migrations

NAME = 'Master N Maker All Nepal Open 15-Red Snooker Championship'
OLD, NEW = '9806448139', '9740881222'


def update_phone(apps, schema_editor):
    Tournament = apps.get_model('tournaments', 'Tournament')
    for t in Tournament.objects.filter(name=NAME):
        fields = []
        if OLD in (t.description or ''):
            t.description = t.description.replace(OLD, NEW)
            fields.append('description')
        if OLD in (t.contact_phone or ''):
            t.contact_phone = t.contact_phone.replace(OLD, NEW)
            fields.append('contact_phone')
        if fields:
            t.save(update_fields=fields)


class Migration(migrations.Migration):
    dependencies = [('tournaments', '0005_update_all_nepal_open_details')]
    operations = [migrations.RunPython(update_phone, migrations.RunPython.noop)]
