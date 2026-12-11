from django.contrib import admin
from django.urls import path, include
from django.templatetags.static import static as static_url
from django.views.generic import RedirectView

from utils.views import private_media


class FaviconRedirect(RedirectView):
    permanent = True

    def get_redirect_url(self, *args, **kwargs):
        # resolved per request, so the hashed static name exists by then
        return static_url('favicons/favicon.ico')
from django.conf import settings
from django.conf.urls.static import static

urlpatterns = [
    # Browsers and search engines look for /favicon.ico at the site root
    path('favicon.ico', FaviconRedirect.as_view()),
    # Private visitor uploads in local development only (signed, expiring links). In production they're on R2.
    path('private-media/<str:token>/', private_media, name='private_media'),
    path('admin/', admin.site.urls),
    path('', include('products.urls', namespace='products')),
    path('cart/', include('cart.urls', namespace='cart')),
    path('orders/', include('orders.urls', namespace='orders')),
    path('accounts/', include('accounts.urls', namespace='accounts')),
    path('accounts/', include('allauth.urls')),
    path('tournaments/', include('tournaments.urls')),
    path('register/', include('registrations.urls')),
]+ static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)

# Serve media files in development
if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
    urlpatterns += static(settings.STATIC_URL, document_root=settings.STATIC_ROOT)

# Admin site customization
admin.site.site_header = "SnookerNepal Administration"
admin.site.site_title = "SnookerNepal Admin"
admin.site.index_title = "Welcome to SnookerNepal Administration"
