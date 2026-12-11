"""Hosted ASGI entrypoint. Requires persistent disk and an explicit HTTPS origin."""
from core import web_security

if not web_security.public_origin():
    raise RuntimeError('Set NIRAVEXEL_PUBLIC_URL to the HTTPS site origin before deployment.')

from core.config import ROOT
if (ROOT / 'bundled/students.json').exists():
    from core.bootstrap import initialize
    initialize()

from core import student_auth, admin_auth
if not student_auth.enabled():
    raise RuntimeError('Import the approved roster before deployment.')
student_auth.init_db()  # Invalidate legacy ID-only sessions before accepting traffic.
if not admin_auth.credential():
    raise RuntimeError('Run admin_setup.py privately on the host before deployment.')

from app import app
