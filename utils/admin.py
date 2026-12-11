"""Admin helpers for previewing private visitor uploads (staff only).

Links are signed and expire after an hour; they only ever appear in admin pages.
"""
from django.utils.html import format_html

from .storage import signed_url


def is_pdf(fieldfile):
    return bool(fieldfile) and fieldfile.name.lower().endswith('.pdf')


def upload_thumb(fieldfile, fallback_text='', size=40, round_=True):
    """Small thumbnail for list pages."""
    radius = '50%' if round_ else '6px'
    if not fieldfile:
        return format_html(
            '<span style="display:inline-flex;width:{0}px;height:{0}px;border-radius:{1};background:#ddd;'
            'color:#666;align-items:center;justify-content:center;font-weight:700;">{2}</span>',
            size, radius, (fallback_text[:1] or '–').upper())
    if is_pdf(fieldfile):
        return format_html(
            '<span style="display:inline-flex;width:{0}px;height:{0}px;border-radius:{1};background:#fdecea;'
            'color:#c1272d;align-items:center;justify-content:center;font-size:10px;font-weight:700;">PDF</span>',
            size, radius)
    return format_html(
        '<img src="{0}" alt="" loading="lazy" referrerpolicy="no-referrer" '
        'style="width:{1}px;height:{1}px;object-fit:cover;border-radius:{2};">',
        signed_url(fieldfile), size, radius)


def upload_preview(fieldfile, empty_text='No file', max_height=320):
    """Larger preview for the change page, with 'Open full image' and 'Download' links."""
    if not fieldfile:
        return empty_text
    view_url, download_url = signed_url(fieldfile), signed_url(fieldfile, download=True)
    link_style = ('display:inline-block;margin:8px 12px 0 0;padding:5px 12px;border-radius:6px;'
                  'background:#f1f3f5;color:#212529;font-weight:600;text-decoration:none;')
    links = format_html(
        '<div><a href="{0}" target="_blank" rel="noopener noreferrer" style="{2}">{3} ↗</a>'
        '<a href="{1}" rel="noopener noreferrer" style="{2}">Download</a></div>'
        '<div style="margin-top:6px;color:#6c757d;font-size:11px;">Private file: these links work for 1 hour.</div>',
        view_url, download_url, link_style, 'Open PDF' if is_pdf(fieldfile) else 'Open full image')
    if is_pdf(fieldfile):
        return format_html('<div><strong>PDF document</strong></div>{}', links)
    return format_html(
        '<a href="{0}" target="_blank" rel="noopener noreferrer"><img src="{0}" alt="" referrerpolicy="no-referrer" '
        'style="max-width:320px;max-height:{1}px;border-radius:8px;border:1px solid #dee2e6;"></a>{2}',
        view_url, max_height, links)
