"""Shared email formatting helpers for consistent headers and valid HTML."""
from email.utils import formataddr, parseaddr

from django.conf import settings
from django.utils.html import escape


def sender_header(default_name='BBD Smart Scheduler'):
    """Format DEFAULT_FROM_EMAIL with a display name so mail clients never show a bare address."""
    raw = getattr(settings, 'DEFAULT_FROM_EMAIL', '') or ''
    name, address = parseaddr(raw)
    if not address:
        address = (getattr(settings, 'EMAIL_HOST_USER', '') or raw).strip()
    return formataddr((name or default_name, address)) if address else raw


def reply_to_list():
    """Return Reply-To: explicit EMAIL_REPLY_TO when set, otherwise the configured sender."""
    for candidate in (
        getattr(settings, 'EMAIL_REPLY_TO', ''),
        getattr(settings, 'DEFAULT_FROM_EMAIL', ''),
        getattr(settings, 'EMAIL_HOST_USER', ''),
    ):
        _, address = parseaddr(candidate or '')
        if address and '@' in address:
            return [address]
    return []


def wrap_html(inner_html, title='BBD Smart Scheduler'):
    """Wrap email HTML fragments in a complete, lightweight HTML document."""
    safe_title = escape(title or 'BBD Smart Scheduler')
    return (
        '<!DOCTYPE html>'
        '<html lang="en">'
        '<head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        f'<title>{safe_title}</title></head>'
        '<body style="font-family:Arial,Helvetica,sans-serif;font-size:14px;'
        'line-height:1.5;color:#1f2937;margin:0;padding:16px;">'
        f'{inner_html}'
        '<hr style="border:none;border-top:1px solid #e5e7eb;margin:20px 0 12px;">'
        '<p style="font-size:12px;color:#6b7280;margin:0;">'
        'Sent by BBD Smart Scheduler, Babu Banarasi Das University.'
        '</p>'
        '</body></html>'
    )
