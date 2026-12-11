"""Tests for private visitor uploads. No network: R2/Cloudinary are replaced by in-memory storage."""
import io
import shutil
import tempfile
import time
from datetime import timedelta
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.core.files.storage import InMemoryStorage
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import CommandError, call_command
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from PIL import Image, ImageCms

from accounts.models import UserProfile
from products.models import Brand, Category, ProductImage
from tournaments.models import Registration, Tournament
from utils import images
from utils.images import compress_image, validate_upload
from utils.storage import LocalPrivateStorage, PrivateUserUploadStorage, get_private_storage, signed_url
from utils.testing import InMemoryPrivateStorageMixin
from utils.uploads import UUIDUploadTo, VisitorUploadFormField

PLAIN_STORAGES = {
    'default': {'BACKEND': 'django.core.files.storage.InMemoryStorage'},
    'staticfiles': {'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'},
}
R2 = dict(R2_ACCOUNT_ID='acc123', R2_ACCESS_KEY_ID='key', R2_SECRET_ACCESS_KEY='secret',
          R2_PRIVATE_BUCKET='private-uploads')
NO_R2 = {k: '' for k in R2}


# ── test files ──────────────────────────────────────────────────────────────

def image_bytes(fmt='JPEG', size=(800, 600), mode='RGB', color=(30, 120, 60), **save_kw):
    buf = io.BytesIO()
    Image.new(mode, size, color).save(buf, format=fmt, **save_kw)
    return buf.getvalue()


def phone_photo(size=(4000, 3000), orientation=6):
    """A 'phone photo': big JPEG, sideways (EXIF orientation), with camera info, GPS and ICC profile."""
    img = Image.new('RGB', size, (200, 40, 40))
    exif = Image.Exif()
    exif[0x0112] = orientation          # Orientation: rotate 90° when displayed
    exif[0x010F] = 'TestCam'            # Make
    exif[0x0110] = 'Model X'            # Model
    gps = exif.get_ifd(0x8825)
    gps.update({1: 'N', 2: (27.0, 42.0, 30.0), 3: 'E', 4: (85.0, 19.0, 10.0)})
    icc = ImageCms.ImageCmsProfile(ImageCms.createProfile('sRGB')).tobytes()
    buf = io.BytesIO()
    img.save(buf, format='JPEG', quality=95, exif=exif, icc_profile=icc)
    return buf.getvalue()


def upload(name, data, content_type='application/octet-stream'):
    return SimpleUploadedFile(name, data, content_type=content_type)


def heic_bytes(size=(1200, 900)):
    import pillow_heif  # noqa: F401  (registered by utils.images)
    buf = io.BytesIO()
    Image.new('RGB', size, (10, 60, 200)).save(buf, format='HEIF', quality=90)
    return buf.getvalue()


def webp_encoder_broken():
    real_save = Image.Image.save

    def save(self, fp, format=None, **kw):
        if format == 'WEBP':
            raise OSError('no webp encoder')
        return real_save(self, fp, format=format, **kw)

    return mock.patch.object(Image.Image, 'save', save)


PDF = b'%PDF-1.4\n1 0 obj << /Type /Catalog >> endobj\ntrailer << /Root 1 0 R >>\n%%EOF\n'


# ── validation ──────────────────────────────────────────────────────────────

class ValidationTests(SimpleTestCase):
    def assertRejected(self, f, code, allow_pdf=False):
        with self.assertRaises(ValidationError) as ctx:
            validate_upload(f, allow_pdf=allow_pdf)
        self.assertEqual(ctx.exception.code, code)
        return ctx.exception

    def test_accepts_real_images(self):
        for name, data in [('a.jpg', image_bytes('JPEG')), ('b.JPEG', image_bytes('JPEG')),
                           ('c.png', image_bytes('PNG')), ('d.webp', image_bytes('WEBP'))]:
            self.assertEqual(validate_upload(upload(name, data)), 'image', name)

    def test_accepts_heic_phone_photo(self):
        try:
            data = heic_bytes()
        except Exception as e:  # pragma: no cover - encoder missing on this machine
            self.skipTest(f'HEIF encoder not available: {e}')
        self.assertEqual(validate_upload(upload('IMG_0001.HEIC', data)), 'image')

    def test_rejects_wrong_type(self):
        err = self.assertRejected(upload('notes.txt', b'hello'), 'invalid_type')
        self.assertIn('JPG, PNG, WEBP or HEIC', err.messages[0])
        self.assertRejected(upload('virus.exe', b'MZ\x90\x00'), 'invalid_type')
        self.assertRejected(upload('anim.gif', image_bytes('GIF')), 'invalid_type')
        self.assertRejected(upload('no_extension', image_bytes('PNG')), 'invalid_type')

    def test_rejects_fake_image(self):
        """The extension says JPG but the content isn't an image: the content decides."""
        self.assertRejected(upload('photo.jpg', b'this is definitely not a jpeg' * 50), 'invalid_image')
        self.assertRejected(upload('photo.png', PDF), 'invalid_image')
        self.assertRejected(upload('photo.png', image_bytes('GIF')), 'invalid_image')   # GIF renamed .png
        truncated = image_bytes('PNG', size=(400, 400))[:200]
        self.assertRejected(upload('broken.png', truncated), 'invalid_image')

    def test_rejects_too_big_before_reading_the_file(self):
        f = upload('huge.jpg', image_bytes('JPEG'))
        f.size = 15 * 1024 * 1024 + 1
        with mock.patch('utils.images.Image.open') as pil_open:
            err = self.assertRejected(f, 'too_big')
        pil_open.assert_not_called()
        self.assertEqual(err.messages[0], 'Photo is too large, please upload one under 15 MB.')

    def test_exactly_15_mb_is_allowed(self):
        f = upload('ok.jpg', image_bytes('JPEG'))
        f.size = 15 * 1024 * 1024
        self.assertEqual(validate_upload(f), 'image')

    def test_pdf_only_where_allowed(self):
        self.assertRejected(upload('receipt.pdf', PDF), 'invalid_type')
        self.assertEqual(validate_upload(upload('receipt.pdf', PDF), allow_pdf=True), 'pdf')
        self.assertRejected(upload('receipt.pdf', b'not a pdf at all'), 'invalid_pdf', allow_pdf=True)

    def test_rejects_absurd_dimensions(self):
        with mock.patch.object(images, 'MAX_PIXELS', 100):
            self.assertRejected(upload('big.png', image_bytes('PNG', size=(20, 20))), 'too_many_pixels')


# ── compression ─────────────────────────────────────────────────────────────

class CompressionTests(SimpleTestCase):
    def open(self, content):
        content.seek(0)
        img = Image.open(io.BytesIO(content.read()))
        img.load()
        return img

    def test_phone_photo_is_rotated_resized_stripped_and_webp(self):
        original = phone_photo()
        with Image.open(io.BytesIO(original)) as src:          # sanity: the test photo has metadata
            self.assertEqual(src.getexif().get(0x010F), 'TestCam')
            self.assertTrue(src.getexif().get_ifd(0x8825))

        out = compress_image(upload('IMG_1234.JPG', original, 'image/jpeg'))
        img = self.open(out)
        self.assertEqual(img.format, 'WEBP')
        self.assertEqual(out.content_type, 'image/webp')
        self.assertEqual(img.size, (1440, 1920))                 # rotated to portrait, longest side 1920
        self.assertEqual(len(img.getexif()), 0)                   # no EXIF at all: no GPS, camera, orientation
        for key in ('exif', 'icc_profile', 'xmp', 'XML:com.adobe.xmp', 'comment'):
            self.assertNotIn(key, img.info)
        out.seek(0)
        data = out.read()
        self.assertNotIn(b'TestCam', data)        # camera make gone from the bytes too
        self.assertNotIn(b'Model X', data)
        self.assertLess(out.size, len(original))

    def test_small_image_is_not_upscaled(self):
        img = self.open(compress_image(upload('small.png', image_bytes('PNG', size=(640, 480)))))
        self.assertEqual(img.size, (640, 480))

    def test_transparency_is_kept(self):
        data = image_bytes('PNG', size=(300, 200), mode='RGBA', color=(0, 0, 0, 0))
        img = self.open(compress_image(upload('logo.png', data)))
        self.assertEqual(img.format, 'WEBP')
        self.assertEqual(img.mode, 'RGBA')
        self.assertEqual(img.getpixel((5, 5))[3], 0)

    def test_falls_back_to_progressive_jpeg_if_webp_fails(self):
        with webp_encoder_broken(), self.assertLogs('utils.images', level='WARNING') as logs:
            out = compress_image(upload('IMG.JPG', phone_photo(), 'image/jpeg'))
        self.assertIn('falling back to JPEG', logs.output[0])
        img = self.open(out)
        self.assertEqual(img.format, 'JPEG')
        self.assertEqual(out.content_type, 'image/jpeg')
        self.assertTrue(img.info.get('progressive') or img.info.get('progression'))
        self.assertEqual(len(img.getexif()), 0)
        self.assertEqual(max(img.size), 1920)

    def test_jpeg_fallback_flattens_transparency(self):
        with webp_encoder_broken(), self.assertLogs('utils.images', level='WARNING'):
            out = compress_image(upload('t.png', image_bytes('PNG', size=(50, 50), mode='RGBA', color=(0, 0, 0, 0))))
        img = self.open(out)
        self.assertEqual((img.format, img.mode), ('JPEG', 'RGB'))
        self.assertEqual(img.getpixel((10, 10)), (255, 255, 255))

    def test_quality_never_below_readable_minimum(self):
        self.assertGreaterEqual(images.WEBP_QUALITY, 75)
        self.assertGreaterEqual(images.JPEG_QUALITY, 75)
        self.assertEqual((images.WEBP_QUALITY, images.JPEG_QUALITY), (80, 82))

    def test_heic_is_converted_to_webp(self):
        try:
            data = heic_bytes(size=(2400, 1800))
        except Exception as e:  # pragma: no cover
            self.skipTest(f'HEIF encoder not available: {e}')
        img = self.open(compress_image(upload('IMG_0001.HEIC', data, 'image/heic')))
        self.assertEqual((img.format, img.size), ('WEBP', (1920, 1440)))

    @override_settings(DEBUG=True)
    def test_logs_sizes_in_development(self):
        with self.assertLogs('utils.images', level='INFO') as logs:
            compress_image(upload('IMG.JPG', phone_photo(), 'image/jpeg'))
        self.assertRegex(logs.output[0], r'Upload compressed: [\d.]+ KB -> [\d.]+ KB')


# ── form field and file names ───────────────────────────────────────────────

class FieldTests(SimpleTestCase):
    def test_form_field_validates_then_compresses(self):
        field = VisitorUploadFormField(required=False)
        out = field.clean(upload('IMG.JPG', phone_photo(), 'image/jpeg'))
        self.assertTrue(out.name.endswith('.webp'))
        with self.assertRaisesMessage(ValidationError, 'valid photo'):
            field.clean(upload('fake.jpg', b'nope' * 100))

    def test_pdf_kept_as_is(self):
        field = VisitorUploadFormField(required=False, allow_pdf=True)
        f = upload('receipt.pdf', PDF, 'application/pdf')
        out = field.clean(f)
        self.assertIs(out, f)
        self.assertEqual(out.read(), PDF)

    def test_existing_file_untouched_when_nothing_new_uploaded(self):
        field = VisitorUploadFormField(required=False)
        self.assertEqual(field.clean(None, 'tournaments/players/2026/12/x.webp'), 'tournaments/players/2026/12/x.webp')

    def test_accept_attribute(self):
        self.assertIn('.heic', VisitorUploadFormField().widget.attrs['accept'])
        self.assertNotIn('pdf', VisitorUploadFormField().widget.attrs['accept'])
        self.assertIn('application/pdf', VisitorUploadFormField(allow_pdf=True).widget.attrs['accept'])

    def test_uuid_names_hide_the_original_filename(self):
        to = UUIDUploadTo('tournaments/players')
        name = to(None, 'Ram Thapa passport 9841234567.webp')
        today = timezone.localdate()
        self.assertRegex(name, rf'^tournaments/players/{today:%Y}/{today:%m}/[0-9a-f]{{32}}\.webp$')
        self.assertNotIn('Ram', name)
        self.assertNotEqual(name, to(None, 'Ram Thapa passport 9841234567.webp'))
        self.assertTrue(to(None, 'evil.php').endswith('.bin'))


# ── which storage is used ───────────────────────────────────────────────────

class StorageSelectionTests(SimpleTestCase):
    @override_settings(**R2)
    def test_r2_when_configured(self):
        st = get_private_storage()
        self.assertIsInstance(st, PrivateUserUploadStorage)
        self.assertEqual(st.bucket_name, 'private-uploads')
        self.assertEqual(st.endpoint_url, 'https://acc123.r2.cloudflarestorage.com')
        self.assertEqual(st.region_name, 'auto')
        self.assertEqual(st.signature_version, 's3v4')
        self.assertTrue(st.querystring_auth)
        self.assertEqual(st.querystring_expire, 3600)
        self.assertFalse(st.file_overwrite)
        self.assertIsNone(st.default_acl)
        self.assertFalse(st.custom_domain)

    @override_settings(**R2)
    def test_r2_links_are_signed_and_expire_after_an_hour(self):
        st = get_private_storage()          # presigning is computed locally: no network call
        url = st.url('tournaments/players/2026/12/abc.webp')
        self.assertTrue(url.startswith('https://private-uploads.acc123.r2.cloudflarestorage.com/'))
        self.assertIn('X-Amz-Signature=', url)
        self.assertIn('X-Amz-Expires=3600', url)
        field_file = mock.Mock(storage=st, name='tournaments/players/2026/12/abc.webp')
        field_file.name = 'tournaments/players/2026/12/abc.webp'
        self.assertIn('response-content-disposition=attachment', signed_url(field_file, download=True))

    @override_settings(**NO_R2)
    def test_local_fallback_without_r2(self):
        self.assertIsInstance(get_private_storage(), LocalPrivateStorage)

    @override_settings(**{**R2, 'R2_SECRET_ACCESS_KEY': ''})
    def test_local_fallback_when_any_r2_setting_missing(self):
        self.assertIsInstance(get_private_storage(), LocalPrivateStorage)

    def test_admin_uploads_still_use_the_default_storage(self):
        """Product images, brand logos, categories and posters are NOT moved to R2."""
        from django.core.files.storage import default_storage
        from django.conf import settings
        self.assertEqual(settings.DEFAULT_FILE_STORAGE, 'cloudinary_storage.storage.MediaCloudinaryStorage')
        for model, field_name in [(ProductImage, 'image'), (Brand, 'logo'), (Category, 'image'),
                                  (Tournament, 'poster')]:
            field = model._meta.get_field(field_name)
            self.assertIs(field.storage, default_storage, f'{model.__name__}.{field_name}')
            self.assertNotIsInstance(field.storage, (PrivateUserUploadStorage, LocalPrivateStorage))

    def test_visitor_fields_use_private_storage(self):
        for model, field_name in [(Registration, 'photo'), (Registration, 'payment_screenshot'),
                                  (UserProfile, 'avatar')]:
            field = model._meta.get_field(field_name)
            self.assertIs(field._storage_callable, get_private_storage, f'{model.__name__}.{field_name}')
            self.assertIsInstance(field.storage, (PrivateUserUploadStorage, LocalPrivateStorage))


# ── local development: signed, expiring links ───────────────────────────────

@override_settings(STORAGES=PLAIN_STORAGES, **NO_R2)
class LocalPrivateLinkTests(TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        override = override_settings(MEDIA_ROOT=self.tmp)
        override.enable()
        self.addCleanup(override.disable)
        self.storage = get_private_storage()
        self.name = self.storage.save('tournaments/players/2026/12/abc.webp', ContentFile(b'RIFF-webp-bytes'))

    def test_signed_link_works(self):
        r = self.client.get(self.storage.url(self.name))
        self.assertEqual(r.status_code, 200)
        self.assertEqual(b''.join(r.streaming_content), b'RIFF-webp-bytes')
        self.assertEqual(r['Cache-Control'], 'private, no-store')
        self.assertIn('noindex', r['X-Robots-Tag'])

    def test_download_link(self):
        r = self.client.get(self.storage.url(self.name, download=True))
        self.assertIn('attachment', r['Content-Disposition'])

    def test_tampered_or_missing_link_is_404(self):
        url = self.storage.url(self.name)
        self.assertEqual(self.client.get(url[:-3] + 'xx/').status_code, 404)
        self.assertEqual(self.client.get('/private-media/nonsense/').status_code, 404)
        self.assertEqual(self.client.get('/media/private/' + self.name).status_code, 404)

    def test_link_expires_after_an_hour(self):
        url = self.storage.url(self.name)
        with mock.patch('django.core.signing.time.time', return_value=time.time() + 3601):
            self.assertEqual(self.client.get(url).status_code, 404)


# ── admin, public pages, cleanup ────────────────────────────────────────────

def make_tournament(**kw):
    today = timezone.localdate()
    data = dict(name='Pokhara Open', city='Pokhara', venue_name='Lakeside Club',
                start_date=today + timedelta(days=10), end_date=today + timedelta(days=12),
                registration_deadline=today + timedelta(days=5), contact_phone='9800000000',
                is_approved=True, entry_fee=500)
    data.update(kw)
    return Tournament.objects.create(**data)


@override_settings(STORAGES=PLAIN_STORAGES)
class AdminAndPrivacyTests(InMemoryPrivateStorageMixin, TestCase):
    def setUp(self):
        super().setUp()
        from allauth.socialaccount.models import SocialApp
        SocialApp.objects.create(provider='google', name='Google', client_id='x', secret='y')
        self.t = make_tournament()
        self.reg = Registration.objects.create(tournament=self.t, full_name='Ram Thapa', phone='9841234567',
                                               city='Pokhara', age=24)
        self.reg.photo.save('p.webp', ContentFile(image_bytes('WEBP')))
        self.reg.payment_screenshot.save('r.pdf', ContentFile(PDF))
        User = get_user_model()
        self.staff = User.objects.create_superuser('admin', 'a@a.com', 'pw')
        self.visitor = User.objects.create_user('visitor', 'v@v.com', 'pw')

    def test_list_page_shows_thumbnails_and_filters(self):
        self.client.force_login(self.staff)
        r = self.client.get(reverse('admin:tournaments_registration_changelist'))
        self.assertContains(r, self.reg.photo.url)
        self.assertContains(r, '>PDF<')
        self.assertContains(r, 'Has payment proof')
        r = self.client.get(reverse('admin:tournaments_registration_changelist'), {'q': '+977 984-1234567'})
        self.assertContains(r, 'Ram Thapa')

    def test_change_page_has_preview_open_and_download(self):
        self.client.force_login(self.staff)
        r = self.client.get(reverse('admin:tournaments_registration_change', args=[self.reg.pk]))
        self.assertContains(r, 'Open full image')
        self.assertContains(r, 'Open PDF')
        self.assertContains(r, 'Download', count=2)
        self.assertContains(r, 'target="_blank" rel="noopener noreferrer"')

    def test_non_staff_cannot_open_admin(self):
        self.client.force_login(self.visitor)
        r = self.client.get(reverse('admin:tournaments_registration_change', args=[self.reg.pk]))
        self.assertEqual(r.status_code, 302)
        self.assertIn('/admin/login/', r['Location'])

    def test_private_files_never_on_public_pages(self):
        for url in ['/', reverse('tournaments:list'), reverse('tournaments:detail', args=[self.t.pk])]:
            html = self.client.get(url).content.decode()
            self.assertNotIn(self.reg.photo.name, html, url)
            self.assertNotIn(self.reg.payment_screenshot.name, html, url)

    def test_csv_export_links_to_admin_not_to_the_file(self):
        self.client.force_login(self.staff)
        r = self.client.post(reverse('admin:tournaments_registration_changelist'),
                             {'action': 'export_csv', '_selected_action': [self.reg.pk]})
        body = r.content.decode('utf-8-sig')
        self.assertIn(reverse('admin:tournaments_registration_change', args=[self.reg.pk]), body)
        self.assertNotIn(self.reg.photo.name, body)

    def test_too_big_photo_shows_friendly_error_on_the_form(self):
        big = upload('big.jpg', b'0' * (15 * 1024 * 1024 + 10), 'image/jpeg')
        r = self.client.post(reverse('tournaments:detail', args=[self.t.pk]),
                             {'full_name': 'Hari', 'phone': '9851234567', 'city': 'Kathmandu', 'age': '30',
                              'photo': big})
        self.assertContains(r, 'Photo is too large, please upload one under 15 MB.')
        self.assertFalse(Registration.objects.filter(phone='9851234567').exists())

    def test_fake_image_rejected_on_the_form(self):
        r = self.client.post(reverse('tournaments:detail', args=[self.t.pk]),
                             {'full_name': 'Hari', 'phone': '9851234567', 'city': 'Kathmandu', 'age': '30',
                              'payment_screenshot': upload('pay.jpg', b'not an image' * 30)})
        self.assertContains(r, "valid photo")
        self.assertFalse(Registration.objects.filter(phone='9851234567').exists())

    def test_public_form_stores_compressed_webp_and_pdf_receipts(self):
        self.client.post(reverse('tournaments:detail', args=[self.t.pk]),
                         {'full_name': 'Hari', 'phone': '9851234567', 'city': 'Kathmandu', 'age': '30',
                          'photo': upload('IMG_1234.JPG', phone_photo(), 'image/jpeg'),
                          'payment_screenshot': upload('esewa receipt.pdf', PDF, 'application/pdf')})
        reg = Registration.objects.get(phone='9851234567')
        self.assertRegex(reg.photo.name, r'^tournaments/players/\d{4}/\d{2}/[0-9a-f]{32}\.webp$')
        self.assertRegex(reg.payment_screenshot.name, r'^tournaments/payments/\d{4}/\d{2}/[0-9a-f]{32}\.pdf$')
        self.assertEqual(self.private_storage.open(reg.payment_screenshot.name).read(), PDF)

    def test_registrant_sees_own_photo_on_success_page(self):
        self.client.post(reverse('tournaments:detail', args=[self.t.pk]),
                         {'full_name': 'Hari', 'phone': '9851234567', 'city': 'Kathmandu', 'age': '30',
                          'photo': upload('me.png', image_bytes('PNG'), 'image/png')})
        reg = Registration.objects.get(phone='9851234567')
        r = self.client.get(reverse('tournaments:success', args=[self.t.pk]))
        self.assertContains(r, reg.photo.url)
        other = self.client_class().get(reverse('tournaments:success', args=[self.t.pk]))   # another visitor
        self.assertNotIn(reg.photo.name, other.content.decode())


@override_settings(STORAGES=PLAIN_STORAGES)
class CleanupTests(InMemoryPrivateStorageMixin, TestCase):
    def setUp(self):
        super().setUp()
        self.t = make_tournament()
        self.reg = Registration.objects.create(tournament=self.t, full_name='Ram', phone='9841234567',
                                               city='Pokhara', age=24)
        self.reg.photo.save('p.webp', ContentFile(b'one'))
        self.reg.payment_screenshot.save('r.pdf', ContentFile(PDF))
        self.photo, self.pay = self.reg.photo.name, self.reg.payment_screenshot.name

    def test_files_deleted_with_the_registration(self):
        with self.captureOnCommitCallbacks(execute=True):
            self.reg.delete()
        self.assertFalse(self.private_storage.exists(self.photo))
        self.assertFalse(self.private_storage.exists(self.pay))

    def test_files_deleted_when_tournament_deleted(self):
        with self.captureOnCommitCallbacks(execute=True):
            self.t.delete()
        self.assertFalse(self.private_storage.exists(self.photo))

    def test_old_file_deleted_when_replaced(self):
        with self.captureOnCommitCallbacks(execute=True):
            self.reg.photo.save('new.webp', ContentFile(b'two'))
        self.assertFalse(self.private_storage.exists(self.photo))
        self.assertTrue(self.private_storage.exists(self.reg.photo.name))
        self.assertTrue(self.private_storage.exists(self.pay))       # untouched

    def test_old_file_deleted_when_cleared(self):
        self.reg.photo = None
        with self.captureOnCommitCallbacks(execute=True):
            self.reg.save()
        self.assertFalse(self.private_storage.exists(self.photo))

    def test_nothing_deleted_when_unchanged(self):
        with self.captureOnCommitCallbacks(execute=True):
            self.reg.is_paid = True
            self.reg.save()
        self.assertTrue(self.private_storage.exists(self.photo))


@override_settings(STORAGES=PLAIN_STORAGES)
class AvatarTests(InMemoryPrivateStorageMixin, TestCase):
    def setUp(self):
        super().setUp()
        self.user = get_user_model().objects.create_user('sita', 's@s.com', 'pw')
        self.client.force_login(self.user)

    def test_avatar_compressed_and_private(self):
        self.client.post(reverse('accounts:profile'), {'avatar': upload('me.jpg', phone_photo(), 'image/jpeg')})
        name = UserProfile.objects.get(user=self.user).avatar.name
        self.assertRegex(name, r'^avatars/\d{4}/\d{2}/[0-9a-f]{32}\.webp$')
        self.assertTrue(self.private_storage.exists(name))

    def test_bad_avatar_rejected_with_message(self):
        r = self.client.post(reverse('accounts:profile'), {'avatar': upload('me.jpg', b'nope' * 50)}, follow=True)
        self.assertContains(r, 'valid photo')
        self.assertFalse(UserProfile.objects.get(user=self.user).avatar)

    def test_old_avatar_deleted_when_replaced(self):
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(reverse('accounts:profile'), {'avatar': upload('a.png', image_bytes('PNG'), 'image/png')})
        first = UserProfile.objects.get(user=self.user).avatar.name
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(reverse('accounts:profile'), {'avatar': upload('b.png', image_bytes('PNG'), 'image/png')})
        self.assertFalse(self.private_storage.exists(first))


# ── copying existing files from Cloudinary to R2 ────────────────────────────

CMD = 'utils.management.commands.migrate_user_uploads_to_r2'


@override_settings(STORAGES=PLAIN_STORAGES)
class MigrateToR2CommandTests(TestCase):
    def setUp(self):
        self.source = InMemoryStorage()        # stands in for Cloudinary
        self.dest = InMemoryStorage()          # stands in for the R2 bucket
        t = make_tournament()
        self.names = ['media/tournaments/players/ram_photo_x7k2', 'media/tournaments/payments/ram_pay_q9w1']
        for name, data in zip(self.names, [image_bytes('JPEG'), image_bytes('PNG')]):
            self.source.save(name, ContentFile(data))
        Registration.objects.create(tournament=t, full_name='Ram', phone='9841234567', city='P', age=20,
                                    photo=self.names[0], payment_screenshot=self.names[1])
        Registration.objects.create(tournament=t, full_name='No files', phone='9841234568', city='P', age=20)
        for target, value in [(f'{CMD}.get_private_storage', lambda: self.dest),
                              (f'{CMD}.PrivateUserUploadStorage', InMemoryStorage),
                              (f'{CMD}.default_source_storage', lambda: self.source)]:
            p = mock.patch(target, value)
            p.start()
            self.addCleanup(p.stop)

    def run_cmd(self, *args):
        out = io.StringIO()
        call_command('migrate_user_uploads_to_r2', *args, stdout=out)
        return out.getvalue()

    def test_dry_run_uploads_nothing(self):
        out = self.run_cmd('--dry-run')
        self.assertIn('would copy', out)
        self.assertIn('would be copied:       2', out)
        self.assertFalse(any(self.dest.exists(n) for n in self.names))

    def test_copies_with_same_names_and_bytes_and_never_touches_cloudinary(self):
        with mock.patch.object(self.source, 'delete') as src_delete, \
                mock.patch.object(self.source, 'save') as src_save:
            out = self.run_cmd()
        src_delete.assert_not_called()
        src_save.assert_not_called()
        self.assertIn('copied now:            2', out)
        for name in self.names:
            self.assertTrue(self.dest.exists(name))
            self.assertEqual(self.dest.open(name).read(), self.source.open(name).read())
        reg = Registration.objects.get(phone='9841234567')
        self.assertEqual([reg.photo.name, reg.payment_screenshot.name], self.names)   # DB unchanged

    def test_second_run_skips_files_already_in_r2(self):
        self.run_cmd()
        out = self.run_cmd()
        self.assertIn('already in R2:         2', out)
        self.assertIn('copied now:            0', out)

    def test_missing_source_file_is_reported_and_others_still_copied(self):
        self.source.delete(self.names[1])
        with self.assertRaisesMessage(CommandError, 'Some files were not copied'):
            self.run_cmd()
        self.assertTrue(self.dest.exists(self.names[0]))

    def test_refuses_to_copy_without_r2(self):
        with mock.patch(f'{CMD}.PrivateUserUploadStorage', type('Never', (), {})):
            with self.assertRaisesMessage(CommandError, 'R2 is not configured'):
                self.run_cmd()

    def test_detects_real_content_type(self):
        from utils.management.commands.migrate_user_uploads_to_r2 import detect_content_type
        self.assertEqual(detect_content_type('media/x', image_bytes('JPEG')), 'image/jpeg')
        self.assertEqual(detect_content_type('media/x', image_bytes('PNG')), 'image/png')
        self.assertEqual(detect_content_type('media/x', PDF), 'application/pdf')
        self.assertEqual(detect_content_type('media/x', b'???'), 'application/octet-stream')
