"""Explicit public origin for hosted deployments; local mode remains loopback-only."""
import os
from urllib.parse import urlsplit


def public_origin():
    value = os.environ.get('NIRAVEXEL_PUBLIC_URL', '').rstrip('/')
    if value:
        parsed = urlsplit(value)
        if parsed.scheme != 'https' or not parsed.hostname or parsed.path or parsed.query or parsed.fragment or parsed.username:
            raise ValueError('NIRAVEXEL_PUBLIC_URL must be an HTTPS origin without a path.')
    return value


def same_origin(request):
    expected = public_origin() or str(request.base_url).rstrip('/')
    return request.headers.get('sec-fetch-site') != 'cross-site' and request.headers.get('origin', expected) == expected
