"""Serves private visitor uploads in local development (when R2 is not configured).

Links come from LocalPrivateStorage.url(): signed and valid for one hour, exactly like
the signed R2 links used in production. Anything else gets a 404.
"""
import mimetypes
import posixpath

from django.core import signing
from django.http import FileResponse, Http404

from .storage import LOCAL_SIGNING_SALT, SIGNED_URL_SECONDS, LocalPrivateStorage, get_private_storage


def private_media(request, token):
    try:
        data = signing.loads(token, salt=LOCAL_SIGNING_SALT, max_age=SIGNED_URL_SECONDS)
    except signing.BadSignature:          # tampered or expired (SignatureExpired is a subclass)
        raise Http404
    storage = get_private_storage()
    name = data.get('n', '')
    if not isinstance(storage, LocalPrivateStorage) or not name or not storage.exists(name):
        raise Http404
    content_type = mimetypes.guess_type(name)[0] or 'application/octet-stream'
    response = FileResponse(storage.open(name, 'rb'), content_type=content_type,
                            as_attachment=bool(data.get('d')), filename=posixpath.basename(name))
    response['Cache-Control'] = 'private, no-store'
    response['X-Content-Type-Options'] = 'nosniff'
    response['X-Robots-Tag'] = 'noindex, nofollow'
    response['Referrer-Policy'] = 'no-referrer'
    return response
