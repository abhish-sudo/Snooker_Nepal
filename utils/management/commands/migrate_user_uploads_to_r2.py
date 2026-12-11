"""Copy existing visitor uploads from Cloudinary to the private R2 bucket.

    python manage.py migrate_user_uploads_to_r2 --dry-run    # show what would be copied
    python manage.py migrate_user_uploads_to_r2              # copy

* Files keep exactly the same name/path, so database records stay valid.
* Files already in R2 are skipped, so it is safe to run more than once.
* Files are copied byte for byte: not compressed, not renamed.
* Nothing is deleted or changed on Cloudinary. Remove old files there yourself once
  everything is checked.
"""
import io
import mimetypes

from django.core.files.base import ContentFile
from django.core.management.base import BaseCommand, CommandError
from PIL import Image, UnidentifiedImageError

from utils.storage import PrivateUserUploadStorage, get_private_storage

# (app label, model, field) for every visitor-upload field that now lives in R2.
VISITOR_UPLOAD_FIELDS = [
    ('tournaments', 'Registration', 'photo'),
    ('tournaments', 'Registration', 'payment_screenshot'),
    ('accounts', 'UserProfile', 'avatar'),
]

PIL_MIME = {'JPEG': 'image/jpeg', 'PNG': 'image/png', 'WEBP': 'image/webp', 'GIF': 'image/gif',
            'HEIF': 'image/heif', 'BMP': 'image/bmp', 'TIFF': 'image/tiff'}


def detect_content_type(name, data):
    """Real type from the bytes: Cloudinary names have no extension, and R2 needs a correct
    Content-Type so images open in the browser instead of downloading."""
    if data[:5] == b'%PDF-':
        return 'application/pdf'
    try:
        import utils.images  # noqa: F401  registers the HEIC opener
        with Image.open(io.BytesIO(data)) as img:
            if img.format in PIL_MIME:
                return PIL_MIME[img.format]
    except (UnidentifiedImageError, OSError, ValueError):
        pass
    return mimetypes.guess_type(name)[0] or 'application/octet-stream'


def default_source_storage():
    from cloudinary_storage.storage import MediaCloudinaryStorage
    return MediaCloudinaryStorage()


class Command(BaseCommand):
    help = 'Copy existing visitor uploads from Cloudinary to the private R2 bucket (same paths, nothing deleted).'

    def add_arguments(self, parser):
        parser.add_argument('--dry-run', action='store_true',
                            help='Only list what would be copied; upload nothing.')

    def handle(self, *args, dry_run=False, **options):
        from django.apps import apps

        dest = get_private_storage()
        r2_ready = isinstance(dest, PrivateUserUploadStorage)
        if not r2_ready and not dry_run:
            raise CommandError('R2 is not configured. Set R2_ACCOUNT_ID, R2_ACCESS_KEY_ID, '
                               'R2_SECRET_ACCESS_KEY and R2_PRIVATE_BUCKET, then run again.')
        if not r2_ready:
            self.stdout.write(self.style.WARNING(
                'R2 is not configured: dry run only lists files, it cannot check what is already in R2.'))
        source = self.get_source_storage()

        mode = 'DRY RUN, nothing will be uploaded' if dry_run else 'COPYING'
        self.stdout.write(f'{mode}: Cloudinary -> R2 bucket (Cloudinary is never modified)\n')
        totals = {'found': 0, 'already': 0, 'copied': 0, 'would_copy': 0, 'missing': 0, 'failed': 0}

        for app_label, model_name, field_name in VISITOR_UPLOAD_FIELDS:
            model = apps.get_model(app_label, model_name)
            names = sorted(set(
                model._default_manager.exclude(**{field_name: ''}).exclude(**{f'{field_name}__isnull': True})
                .values_list(field_name, flat=True)
            ))
            self.stdout.write(self.style.MIGRATE_HEADING(f'{model_name}.{field_name}: {len(names)} file(s)'))
            for name in names:
                totals['found'] += 1
                try:
                    if r2_ready and dest.exists(name):
                        totals['already'] += 1
                        self.stdout.write(f'  skip (already in R2)  {name}')
                        continue
                    if dry_run:
                        totals['would_copy'] += 1
                        self.stdout.write(f'  would copy            {name}')
                        continue
                    try:
                        with source.open(name, 'rb') as fh:
                            data = fh.read()
                    except (IOError, OSError):
                        totals['missing'] += 1
                        self.stdout.write(self.style.WARNING(f'  MISSING on Cloudinary {name}'))
                        continue
                    content = ContentFile(data)
                    content.content_type = detect_content_type(name, data)
                    saved = dest.save(name, content)
                    if saved != name:
                        totals['failed'] += 1
                        self.stdout.write(self.style.ERROR(
                            f'  NAME CHANGED          {name} -> {saved} (database not updated; check manually)'))
                        continue
                    totals['copied'] += 1
                    self.stdout.write(self.style.SUCCESS(
                        f'  copied                {name}  ({len(data) / 1024:.0f} KB, {content.content_type})'))
                except Exception as exc:  # keep going; report at the end
                    totals['failed'] += 1
                    self.stdout.write(self.style.ERROR(f'  FAILED                {name}: {exc}'))

        self.stdout.write('\nSummary')
        self.stdout.write(f"  files in database:     {totals['found']}")
        self.stdout.write(f"  already in R2:         {totals['already']}")
        if dry_run:
            self.stdout.write(f"  would be copied:       {totals['would_copy']}")
        else:
            self.stdout.write(f"  copied now:            {totals['copied']}")
            self.stdout.write(f"  missing on Cloudinary: {totals['missing']}")
            self.stdout.write(f"  failed:                {totals['failed']}")
        self.stdout.write('  Cloudinary was not modified.')
        if totals['failed'] or totals['missing']:
            raise CommandError('Some files were not copied; see the lines above. Re-running is safe.')

    def get_source_storage(self):
        return default_source_storage()
