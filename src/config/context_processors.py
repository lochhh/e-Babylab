"""Template context processors."""

from django.conf import settings


def app_version(request):
    """Expose the running app version to templates."""
    return {"APP_VERSION": settings.APP_VERSION}
