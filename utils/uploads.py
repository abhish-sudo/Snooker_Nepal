"""Building blocks for visitor uploads.

    photo = VisitorUploadField(storage=get_private_storage, upload_to=UUIDUploadTo('tournaments/players'))

gives a field that, in every form built from the model (public forms and the admin):
  * validates size / type / real content       (utils.images.validate_upload)
  * compresses images, strips metadata          (utils.images.compress_image)
  * stores under a random name in a dated folder, e.g. tournaments/players/2026/12/<uuid>.webp

register_upload_cleanup(Model, 'field', ...) deletes the stored file when the object is
deleted or the file is replaced.
"""
import logging
import os
import uuid

from django import forms
from django.core.files.uploadedfile import UploadedFile
from django.db import models, transaction
from django.db.models.signals import post_delete, pre_save
from django.utils import timezone
from django.utils.deconstruct import deconstructible

from .images import IMAGE_EXTENSIONS, PDF_EXTENSIONS, compress_image, validate_upload

logger = logging.getLogger(__name__)

SAFE_EXTENSIONS = IMAGE_EXTENSIONS | PDF_EXTENSIONS


@deconstructible
class UUIDUploadTo:
    """upload_to that ignores the visitor's file name: <prefix>/<YYYY>/<MM>/<uuid>.<ext>."""

    def __init__(self, prefix):
        self.prefix = prefix.strip('/')

    def __call__(self, instance, filename):
        ext = os.path.splitext(filename)[1].lower().lstrip('.')
        if ext not in SAFE_EXTENSIONS:
            ext = 'bin'
        today = timezone.localdate()
        return f'{self.prefix}/{today:%Y}/{today:%m}/{uuid.uuid4().hex}.{ext}'

    def __eq__(self, other):
        return isinstance(other, UUIDUploadTo) and other.prefix == self.prefix

    def __hash__(self):
        return hash(self.prefix)


class VisitorUploadFormField(forms.FileField):
    """Form field: validates, then compresses images. PDFs (if allowed) are kept as they are."""

    def __init__(self, *, allow_pdf=False, **kwargs):
        self.allow_pdf = allow_pdf
        super().__init__(**kwargs)
        accept = 'image/jpeg,image/png,image/webp,image/heic,image/heif,.heic,.heif'
        if allow_pdf:
            accept += ',application/pdf'
        self.widget.attrs.setdefault('accept', accept)

    def clean(self, data, initial=None):
        value = super().clean(data, initial)
        if isinstance(data, UploadedFile) and value is data:      # a new file was uploaded
            if validate_upload(value, allow_pdf=self.allow_pdf) == 'image':
                return compress_image(value)
            value.seek(0)
        return value


class VisitorUploadField(models.FileField):
    """Model field for files uploaded by website visitors (see module docstring)."""

    def __init__(self, *args, allow_pdf=False, **kwargs):
        self.allow_pdf = allow_pdf
        super().__init__(*args, **kwargs)

    def deconstruct(self):
        name, path, args, kwargs = super().deconstruct()
        if self.allow_pdf:
            kwargs['allow_pdf'] = True
        return name, path, args, kwargs

    def formfield(self, **kwargs):
        return super().formfield(**{
            'form_class': VisitorUploadFormField,
            'allow_pdf': self.allow_pdf,
            **kwargs,
        })


def _delete_later(storage, name):
    """Delete a stored file once the database change is committed (never on rollback)."""
    def run():
        try:
            storage.delete(name)
        except Exception:
            logger.exception('Could not delete stored file %s', name)
    transaction.on_commit(run)


def register_upload_cleanup(model, *field_names):
    """Delete stored files when ``model`` objects are deleted or their files replaced/cleared."""

    def remember_old_files(sender, instance, raw=False, **kwargs):
        if raw or not instance.pk:
            return
        old = sender._default_manager.filter(pk=instance.pk).values(*field_names).first()
        if not old:
            return
        for field_name in field_names:
            old_name = old[field_name]
            new_name = getattr(instance, field_name).name
            if old_name and old_name != new_name:
                _delete_later(sender._meta.get_field(field_name).storage, old_name)

    def delete_files(sender, instance, **kwargs):
        for field_name in field_names:
            f = getattr(instance, field_name)
            if f and f.name:
                _delete_later(f.storage, f.name)

    uid = f'upload-cleanup-{model._meta.label_lower}'
    pre_save.connect(remember_old_files, sender=model, weak=False, dispatch_uid=uid + '-replace')
    post_delete.connect(delete_files, sender=model, weak=False, dispatch_uid=uid + '-delete')
