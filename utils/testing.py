"""Test helpers: keep visitor uploads in memory, never on R2, Cloudinary or the local disk."""
from unittest import mock

from django.core.files.storage import InMemoryStorage


def private_upload_fields():
    from accounts.models import UserProfile
    from tournaments.models import Registration
    return [
        Registration._meta.get_field('photo'),
        Registration._meta.get_field('payment_screenshot'),
        UserProfile._meta.get_field('avatar'),
    ]


class InMemoryPrivateStorageMixin:
    """TestCase mixin: every private upload field stores into ``self.private_storage`` (in memory)."""

    def setUp(self):
        super().setUp()
        self.private_storage = InMemoryStorage()
        for field in private_upload_fields():
            patcher = mock.patch.object(field, 'storage', self.private_storage)
            patcher.start()
            self.addCleanup(patcher.stop)
