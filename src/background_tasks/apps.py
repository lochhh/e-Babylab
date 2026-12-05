"""Background tasks app configuration."""

from django.apps import AppConfig


class BackgroundTasksConfig(AppConfig):
    """Lists background task runs in the admin, apart from the experiments."""

    name = "background_tasks"
    verbose_name = "Background tasks"
