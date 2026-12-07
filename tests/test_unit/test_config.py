"""Unit tests for the config package (dashboard, settings, urls, wsgi)."""

import importlib
import os
from unittest.mock import patch

import pytest

# ---------------------------------------------------------------------------
# config/wsgi.py
# ---------------------------------------------------------------------------


class TestWsgi:
    """Tests for the config/wsgi.py WSGI application entry point."""

    def test_application_is_callable(self):
        """The WSGI application exported by wsgi.py is callable."""
        from config import wsgi

        assert callable(wsgi.application)

    def test_django_settings_module_env_var_is_set(self):
        """wsgi.py ensures DJANGO_SETTINGS_MODULE defaults to config.settings."""
        import config.wsgi  # noqa: F401 - ensure the module is imported

        assert os.environ.get("DJANGO_SETTINGS_MODULE") == "config.settings"


# ---------------------------------------------------------------------------
# config/settings.py
# ---------------------------------------------------------------------------


class TestSettings:
    """Tests for config/settings.py values and environment-driven branches."""

    def test_dev_debug_is_true_by_default(self):
        """Without DJANGO_ENV=prod, DEBUG is True."""
        import config.settings as s

        assert s.DEBUG is True

    def test_prod_branch_sets_debug_false_and_proxy_headers(self, monkeypatch):
        """Verify DJANGO_ENV=prod disables DEBUG and enables reverse-proxy headers."""
        import config.settings as s

        monkeypatch.setenv("DJANGO_ENV", "prod")
        importlib.reload(s)
        try:
            assert s.DEBUG is False
            assert s.ALLOWED_HOSTS == ["localhost"]
            assert s.USE_X_FORWARDED_HOST is True
            assert s.SECURE_PROXY_SSL_HEADER == ("HTTP_X_FORWARDED_PROTO", "https")
        finally:
            monkeypatch.delenv("DJANGO_ENV", raising=False)
            importlib.reload(s)

    def test_tasks_use_the_database_backend(self):
        """Background tasks are queued in the database and run by db_worker."""
        import config.settings as s

        assert "django_tasks_db" in s.INSTALLED_APPS
        assert s.TASKS["default"]["BACKEND"] == "django_tasks_db.DatabaseBackend"

    def test_tests_run_tasks_immediately(self, settings):
        """The test session swaps in the immediate backend, so no worker is needed."""
        from django.tasks import task_backends
        from django.tasks.backends.immediate import ImmediateBackend

        assert (
            settings.TASKS["default"]["BACKEND"]
            == "django.tasks.backends.immediate.ImmediateBackend"
        )
        assert isinstance(task_backends["default"], ImmediateBackend)

    def test_secret_key_is_non_empty_string(self):
        """SECRET_KEY is always a non-empty string (env var or default)."""
        import config.settings as s

        assert isinstance(s.SECRET_KEY, str)
        assert len(s.SECRET_KEY) > 0

    def test_altcha_hmac_key_derives_from_secret_key_when_unset(self, monkeypatch):
        """Without ALTCHA_HMAC_KEY, it falls back to a hash of SECRET_KEY."""
        import hashlib

        import config.settings as s

        monkeypatch.delenv("ALTCHA_HMAC_KEY", raising=False)
        importlib.reload(s)
        try:
            expected = hashlib.sha256(f"{s.SECRET_KEY}:altcha".encode()).hexdigest()
            assert expected == s.ALTCHA_HMAC_KEY
        finally:
            importlib.reload(s)

    def test_altcha_hmac_key_uses_env_var_when_set(self, monkeypatch):
        """An explicit ALTCHA_HMAC_KEY env var overrides the derived default."""
        import config.settings as s

        monkeypatch.setenv("ALTCHA_HMAC_KEY", "explicit-key")
        importlib.reload(s)
        try:
            assert s.ALTCHA_HMAC_KEY == "explicit-key"
        finally:
            monkeypatch.delenv("ALTCHA_HMAC_KEY", raising=False)
            importlib.reload(s)

    def test_db_port_is_integer(self):
        """Database PORT is cast to int."""
        import config.settings as s

        assert isinstance(s.DATABASES["default"]["PORT"], int)

    def test_webcam_test_root_is_subdirectory_of_webcam_root(self):
        """WEBCAM_TEST_ROOT is nested inside WEBCAM_ROOT."""
        import config.settings as s

        assert s.WEBCAM_TEST_ROOT.startswith(s.WEBCAM_ROOT)

    def test_static_and_media_roots_under_base_dir(self):
        """STATIC_ROOT, MEDIA_ROOT, and REPORTS_ROOT are all under BASE_DIR."""
        import config.settings as s

        assert s.STATIC_ROOT.startswith(s.BASE_DIR)
        assert s.MEDIA_ROOT.startswith(s.BASE_DIR)
        assert s.REPORTS_ROOT.startswith(s.BASE_DIR)


# ---------------------------------------------------------------------------
# config/dashboard.py
# ---------------------------------------------------------------------------


class TestCustomIndexDashboard:
    """Tests for the Grappelli CustomIndexDashboard configuration."""

    def test_init_with_context_appends_correct_modules(self):
        """init_with_context appends the dashboard modules in the expected order."""
        from grappelli.dashboard import modules

        from config.dashboard import CustomIndexDashboard

        dashboard = CustomIndexDashboard()
        dashboard.init_with_context(None)
        assert len(dashboard.children) == 5
        assert isinstance(dashboard.children[0], modules.RecentActions)
        for child in dashboard.children[1:]:
            assert isinstance(child, modules.ModelList)

    def test_calibration_runs_have_their_own_group(self):
        """Calibration runs are under "Background tasks", not "Experiments"."""
        from config.dashboard import CustomIndexDashboard

        dashboard = CustomIndexDashboard()
        dashboard.init_with_context(None)
        groups = {child.title: child for child in dashboard.children[1:]}

        assert "background_tasks.*" in groups["Experiments"].exclude
        assert "django_tasks_db.*" in groups["Experiments"].exclude
        assert list(groups["Background tasks"].models) == ["background_tasks.*"]


# ---------------------------------------------------------------------------
# config/urls.py
# ---------------------------------------------------------------------------


class TestProtectedServe:
    """Tests for the protected_serve view that guards webcam recording files."""

    def test_anonymous_user_is_redirected_to_login(self, rf):
        """An unauthenticated request to protected_serve redirects to login."""
        from django.contrib.auth.models import AnonymousUser

        from config.urls import protected_serve

        request = rf.get("/webcam/test.webm")
        request.user = AnonymousUser()

        response = protected_serve(request, "test.webm", document_root="/tmp")

        assert response.status_code == 302

    @pytest.mark.django_db
    def test_authenticated_user_delegates_to_serve(self, rf, user):
        """Verify authenticated requests to protected_serve delegate to static.serve."""
        from django.http import HttpResponse

        from config.urls import protected_serve

        request = rf.get("/webcam/test.webm")
        request.user = user

        mock_response = HttpResponse("ok")
        with patch("config.urls.serve", return_value=mock_response) as mock_serve:
            result = protected_serve(request, "test.webm", document_root="/path")

        mock_serve.assert_called_once_with(request, "test.webm", "/path", False)
        assert result is mock_response


# ---------------------------------------------------------------------------
# config/context_processors.py
# ---------------------------------------------------------------------------


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("client_fixture", "url", "shown"),
    [
        ("admin_client", "/admin/", True),
        ("admin_client", "/admin/auth/user/add/", True),
        ("client", "/admin/login/", False),
    ],
)
def test_admin_app_version(request, settings, client_fixture, url, shown):
    """The admin header shows the running version, but only when logged in."""
    settings.APP_VERSION = "v9.9.9"
    response = request.getfixturevalue(client_fixture).get(url)
    assert response.status_code == 200
    assert (b"v9.9.9" in response.content) is shown
