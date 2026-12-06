from decimal import Decimal, InvalidOperation

from django import template

register = template.Library()


@register.filter
def npr(value):
    """Format a number the Nepali way: 1005000 -> 10,05,000."""
    try:
        n = int(Decimal(str(value)))
    except (InvalidOperation, TypeError, ValueError):
        return value
    sign, s = ('-' if n < 0 else ''), str(abs(n))
    if len(s) <= 3:
        return sign + s
    head, tail = s[:-3], s[-3:]
    groups = []
    while len(head) > 2:
        groups.insert(0, head[-2:])
        head = head[:-2]
    if head:
        groups.insert(0, head)
    return sign + ','.join(groups) + ',' + tail
