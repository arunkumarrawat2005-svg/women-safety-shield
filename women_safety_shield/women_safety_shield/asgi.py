"""Backwards-compatible ASGI shim redirecting to safety_shield.asgi."""
from safety_shield.asgi import application  # noqa: F401
