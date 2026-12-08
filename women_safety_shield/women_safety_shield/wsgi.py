"""Backwards-compatible WSGI shim redirecting to safety_shield.wsgi."""
from safety_shield.wsgi import app, application  # noqa: F401
