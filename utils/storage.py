"""Private storage for files uploaded by website visitors.

* With R2_ACCOUNT_ID, R2_ACCESS_KEY_ID, R2_SECRET_ACCESS_KEY and R2_PRIVATE_BUCKET set,
  files go to a PRIVATE Cloudflare R2 bucket. They can only be opened through signed
  links that expire after SIGNED_URL_SECONDS.
* Without them (local development), files are kept on disk in MEDIA_ROOT/private and
  served by a Django view that also requires a signed, expiring link. The behaviour is
  the same either way, so nothing has to change between development and production.

Only fields that pass ``storage=get_private_storage`` use this. The default storage
(Cloudinary, used for product images, brand logos, posters etc.) is untouched.
"""
import logging
import posixpath
from pathlib import Path

from django.conf import settings
from django.core import signing
from django.core.files.storage import FileSystemStorage
from django.urls import reverse
from storages.backends.s3 import S3Storage

logger = logging.getLogger(__name__)

SIGNED_URL_SECONDS = 60 * 60          # signed links stop working after 1 hour
LOCAL_SIGNING_SALT = 'utils.private-media'
_warned_local_fallback = False
R2_SETTINGS = ('R2_ACCOUNT_ID', 'R2_ACCESS_KEY_ID', 'R2_SECRET_ACCESS_KEY', 'R2_PRIVATE_BUCKET')


def r2_configured():
    return all(getattr(settings, key, '') for key in R2_SETTINGS)


class PrivateUserUploadStorage(S3Storage):
    """Private Cloudflare R2 bucket (S3 API). Every URL it returns is signed and expires."""

    def __init__(self, **overrides):
        from botocore.config import Config

        options = {
            'bucket_name': settings.R2_PRIVATE_BUCKET,
            'endpoint_url': f'https://{settings.R2_ACCOUNT_ID}.r2.cloudflarestorage.com',
            'access_key': settings.R2_ACCESS_KEY_ID,
            'secret_key': settings.R2_SECRET_ACCESS_KEY,
            'region_name': 'auto',
            'signature_version': 's3v4',
            'querystring_auth': True,                  # signed links only
            'querystring_expire': SIGNED_URL_SECONDS,
            'file_overwrite': False,                   # never replace an existing object
            'default_acl': None,                       # R2 has no ACLs; the bucket stays private
            'custom_domain': None,                     # never build unsigned public URLs
            'location': '',
            # Only send checksums when required: keeps uploads compatible with R2.
            'client_config': Config(
                signature_version='s3v4',
                s3={'addressing_style': 'virtual'},
                request_checksum_calculation='when_required',
                response_checksum_validation='when_required',
            ),
        }
        options.update(overrides)
        super().__init__(**options)


class LocalPrivateStorage(FileSystemStorage):
    """Development fallback: files on local disk, reachable only through signed, expiring links."""

    def __init__(self):
        super().__init__(location=Path(settings.MEDIA_ROOT) / 'private', base_url=None)

    def url(self, name, download=False):
        token = signing.dumps({'n': name, 'd': bool(download)}, salt=LOCAL_SIGNING_SALT)
        return reverse('private_media', args=[token])


def get_private_storage():
    """Storage for visitor uploads. Passed as ``storage=`` (a callable) on those model fields."""
    global _warned_local_fallback
    if r2_configured():
        return PrivateUserUploadStorage()
    if not settings.DEBUG and not _warned_local_fallback:
        _warned_local_fallback = True
        logger.warning(
            'R2 is not configured (R2_ACCOUNT_ID, R2_ACCESS_KEY_ID, R2_SECRET_ACCESS_KEY, '
            'R2_PRIVATE_BUCKET): visitor uploads are being kept on the local disk.'
        )
    return LocalPrivateStorage()


def signed_url(fieldfile, download=False):
    """A link to a stored file. For private storage it is signed and expires after an hour.

    ``download=True`` asks the browser to save the file instead of showing it.
    """
    if not fieldfile:
        return ''
    storage, name = fieldfile.storage, fieldfile.name
    if download:
        filename = posixpath.basename(name)
        if isinstance(storage, S3Storage):
            return storage.url(name, parameters={
                'ResponseContentDisposition': f'attachment; filename="{filename}"',
            })
        if isinstance(storage, LocalPrivateStorage):
            return storage.url(name, download=True)
    return fieldfile.url
