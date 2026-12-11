"""Validation and compression for files uploaded by website visitors.

validate_upload()  checks size, extension AND the real file content before anything is saved.
compress_image()   fixes rotation, strips all metadata (EXIF, GPS, camera info), resizes to at
                   most MAX_SIDE px and re-encodes as WEBP (JPEG if WEBP fails).

Both are used by utils.uploads.VisitorUploadField, so every model field declared with it
gets this automatically, in public forms and in the admin.
"""
import io
import logging

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from PIL import Image, ImageCms, ImageOps, UnidentifiedImageError

try:  # phone photos (iPhone HEIC/HEIF)
    from pillow_heif import register_heif_opener
    register_heif_opener()
    HEIF_SUPPORTED = True
except ImportError:  # pragma: no cover
    HEIF_SUPPORTED = False

logger = logging.getLogger(__name__)

MAX_UPLOAD_MB = 15
MAX_UPLOAD_BYTES = MAX_UPLOAD_MB * 1024 * 1024
MAX_SIDE = 1920             # longest side after resizing (smaller images are never upscaled)
MAX_PIXELS = 60_000_000     # refuse absurd dimensions (decompression bombs)
WEBP_QUALITY = 80
JPEG_QUALITY = 82
MIN_QUALITY = 75            # below this, small text in screenshots stops being readable
assert min(WEBP_QUALITY, JPEG_QUALITY) >= MIN_QUALITY

IMAGE_EXTENSIONS = {'jpg', 'jpeg', 'png', 'webp', 'heic', 'heif'}
IMAGE_FORMATS = {'JPEG', 'PNG', 'WEBP', 'HEIF'}   # what Pillow must detect from the content
PDF_EXTENSIONS = {'pdf'}

TOO_BIG = f'This file is too large. Please upload one under {MAX_UPLOAD_MB} MB.'
TOO_BIG_PHOTO = f'Photo is too large, please upload one under {MAX_UPLOAD_MB} MB.'
WRONG_TYPE = 'Please upload a photo (JPG, PNG, WEBP or HEIC).'
WRONG_TYPE_PDF = 'Please upload a photo (JPG, PNG, WEBP or HEIC) or a PDF.'
NOT_AN_IMAGE = "This file isn't a valid photo. Please choose a JPG, PNG, WEBP or HEIC image."
NOT_A_PDF = "This file isn't a valid PDF. Please choose another file."
TOO_MANY_PIXELS = 'This photo is too large to process. Please upload a smaller one.'


def _extension(name):
    return name.rsplit('.', 1)[-1].lower() if name and '.' in name else ''


def validate_upload(upload, allow_pdf=False):
    """Check an uploaded file before anything is saved. Returns 'image' or 'pdf'.

    Raises ValidationError with a friendly message for: files over MAX_UPLOAD_MB, wrong
    extensions, and files whose real content doesn't match (e.g. a renamed .exe or text file).
    """
    size = getattr(upload, 'size', None)
    if size is not None and size > MAX_UPLOAD_BYTES:     # checked first, before reading it
        raise ValidationError(TOO_BIG if allow_pdf else TOO_BIG_PHOTO, code='too_big')

    ext = _extension(getattr(upload, 'name', ''))
    allowed = IMAGE_EXTENSIONS | (PDF_EXTENSIONS if allow_pdf else set())
    if ext not in allowed:
        raise ValidationError(WRONG_TYPE_PDF if allow_pdf else WRONG_TYPE, code='invalid_type')

    upload.seek(0)
    if ext in PDF_EXTENSIONS:
        head = upload.read(1024)
        upload.seek(0)
        if not head.lstrip().startswith(b'%PDF-'):
            raise ValidationError(NOT_A_PDF, code='invalid_pdf')
        return 'pdf'

    try:
        with Image.open(upload) as img:
            fmt, (width, height) = img.format, img.size
            img.verify()                       # reads the file structure, catches corrupt data
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError, SyntaxError,
            ValueError, TypeError, IndexError, EOFError):
        raise ValidationError(NOT_AN_IMAGE, code='invalid_image')
    finally:
        upload.seek(0)

    if fmt not in IMAGE_FORMATS:
        raise ValidationError(NOT_AN_IMAGE, code='invalid_image')
    if width * height > MAX_PIXELS:
        raise ValidationError(TOO_MANY_PIXELS, code='too_many_pixels')
    return 'image'


def _to_srgb(img, icc_profile):
    """Convert colour-managed photos (e.g. iPhone Display P3) to sRGB before the profile is dropped."""
    if not icc_profile or img.mode not in ('RGB', 'RGBA'):
        return img
    try:
        src = ImageCms.ImageCmsProfile(io.BytesIO(icc_profile))
        return ImageCms.profileToProfile(img, src, ImageCms.createProfile('sRGB'), outputMode=img.mode)
    except Exception:
        return img


def compress_image(upload):
    """Return a compressed copy of an uploaded image as a ContentFile (WEBP, or JPEG fallback).

    - rotation fixed from EXIF, so phone photos aren't sideways
    - ALL metadata removed (EXIF, GPS location, camera info, ICC/XMP)
    - longest side at most MAX_SIDE px, never upscaled
    - WEBP quality 80 (transparency kept); JPEG quality 82 progressive if WEBP fails
    """
    upload.seek(0)
    original_size = getattr(upload, 'size', None)

    with Image.open(upload) as src:
        icc = src.info.get('icc_profile')
        img = ImageOps.exif_transpose(src)        # always returns a new image
    has_alpha = img.mode in ('RGBA', 'LA', 'PA') or (img.mode == 'P' and 'transparency' in img.info)
    img = img.convert('RGBA' if has_alpha else 'RGB')
    img = _to_srgb(img, icc)
    img.thumbnail((MAX_SIDE, MAX_SIDE), Image.LANCZOS)   # only ever shrinks

    # Copy just the pixels into a brand-new image: nothing from the original file's
    # metadata (EXIF, GPS, camera, ICC, XMP, comments) can survive.
    clean = Image.new(img.mode, img.size)
    clean.paste(img)

    buf = io.BytesIO()
    try:
        clean.save(buf, format='WEBP', quality=WEBP_QUALITY, method=6)
        ext, content_type = 'webp', 'image/webp'
    except Exception:
        logger.warning('WEBP encoding failed, falling back to JPEG', exc_info=True)
        buf = io.BytesIO()
        flat = clean
        if clean.mode == 'RGBA':
            flat = Image.new('RGB', clean.size, (255, 255, 255))
            flat.paste(clean, mask=clean.getchannel('A'))
        flat.save(buf, format='JPEG', quality=JPEG_QUALITY, optimize=True, progressive=True)
        ext, content_type = 'jpg', 'image/jpeg'

    data = buf.getvalue()
    if settings.DEBUG and original_size:
        logger.info('Upload compressed: %.1f KB -> %.1f KB (%d%% smaller), %dx%d %s',
                    original_size / 1024, len(data) / 1024,
                    max(0, round(100 - 100 * len(data) / original_size)),
                    clean.width, clean.height, ext.upper())

    out = ContentFile(data, name=f'upload.{ext}')   # final name is a UUID, see uploads.UUIDUploadTo
    out.content_type = content_type
    return out
