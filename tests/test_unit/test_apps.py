"""Tests for ExperimentsConfig.ready() filer patch."""

from unittest.mock import patch

import pytest
from django.template import Context, Template
from filer.settings import FILER_TABLE_ICON_SIZE


class FakeFile:
    """Minimal file-like object that accepts arbitrary attribute assignment."""


@pytest.fixture
def fake_file():
    """Return a fresh FakeFile with no attributes set."""
    return FakeFile()


def _call_tag(file_obj):
    """Render the file_icon_url simple tag and return its string output."""
    t = Template("{% load filer_admin_tags %}{% file_icon_url myfile %}")
    return t.render(Context({"myfile": file_obj}))


class TestFileIconUrlPatch:
    """Tests for the file_icon_url tag registered by ExperimentsConfig.ready()."""

    def test_returns_highres_url_when_present(self, fake_file):
        """Tag returns highres_url when file_icon_context provides one."""
        with patch("filer.templatetags.filer_admin_tags.file_icon_context") as mock_ctx:
            mock_ctx.return_value = {
                "highres_url": "/media/thumb@2x.png",
                "icon_url": "/static/filer/icons/file-unknown.svg",
            }
            result = _call_tag(fake_file)
        assert result == "/media/thumb@2x.png"

    def test_falls_back_to_icon_url_when_no_highres(self, fake_file):
        """Tag falls back to icon_url when highres_url is absent from context."""
        with patch("filer.templatetags.filer_admin_tags.file_icon_context") as mock_ctx:
            mock_ctx.return_value = {"icon_url": "/static/filer/icons/file-unknown.svg"}
            result = _call_tag(fake_file)
        assert result == "/static/filer/icons/file-unknown.svg"

    def test_hyphen_not_escapejs_escaped(self, fake_file):
        r"""Hyphens must appear as raw '-', not as escapejs-encoded '-'."""
        with patch("filer.templatetags.filer_admin_tags.file_icon_context") as mock_ctx:
            mock_ctx.return_value = {"icon_url": "/static/filer/icons/file-unknown.svg"}
            result = _call_tag(fake_file)
        assert "-" in result
        assert "\\u002D" not in result

    def test_file_icon_context_called_with_double_table_icon_size(self, fake_file):
        """Tag passes 2x FILER_TABLE_ICON_SIZE as width and height."""
        expected_size = 2 * FILER_TABLE_ICON_SIZE
        with patch("filer.templatetags.filer_admin_tags.file_icon_context") as mock_ctx:
            mock_ctx.return_value = {"icon_url": "/static/icon.svg"}
            _call_tag(fake_file)
        mock_ctx.assert_called_once_with(fake_file, False, expected_size, expected_size)

    def test_result_cached_on_file_object(self, fake_file):
        """Second call with same file object skips file_icon_context entirely."""
        with patch("filer.templatetags.filer_admin_tags.file_icon_context") as mock_ctx:
            mock_ctx.return_value = {"icon_url": "/static/icon.svg"}
            _call_tag(fake_file)
            _call_tag(fake_file)
        mock_ctx.assert_called_once()

    def test_cache_attribute_set_on_file_object(self, fake_file):
        """Resolved URL is stored on the file object as _file_icon_url_safe_cache."""
        with patch("filer.templatetags.filer_admin_tags.file_icon_context") as mock_ctx:
            mock_ctx.return_value = {"icon_url": "/static/icon.svg"}
            _call_tag(fake_file)
        assert fake_file._file_icon_url_safe_cache == "/static/icon.svg"


def _send_post_migrate(plan=()):
    from django.apps import apps
    from django.db.models.signals import post_migrate

    post_migrate.send(
        sender=apps.get_app_config("experiments"),
        app_config=apps.get_app_config("experiments"),
        verbosity=0,
        interactive=False,
        using="default",
        apps=apps,
        plan=list(plan),
    )


@pytest.mark.django_db
def test_post_migrate_requeues_outdated_and_stopped_calibrations(
    monkeypatch, instrument_row_factory
):
    """After migrate, outdated calibrations and runs whose worker stopped are queued.

    A failed first calibration isn't retried on every deploy, and a second migrate
    doesn't queue the same instruments again.
    """
    import datetime
    from types import SimpleNamespace

    from django.utils import timezone

    from experiments.cdi import calibration, cat
    from experiments.models import Instrument

    minutes_ago = timezone.now() - datetime.timedelta(minutes=10)
    outdated = instrument_row_factory(method_revision=cat.METHOD_REVISION - 1)
    failed_old = instrument_row_factory(
        status=Instrument.FAILED, method_revision=cat.METHOD_REVISION - 1
    )
    stopped = instrument_row_factory(
        status=Instrument.CALIBRATING,
        method_revision=None,
        calibration_heartbeat=minutes_ago,
    )
    instrument_row_factory()  # current
    instrument_row_factory(
        status=Instrument.CALIBRATING,
        method_revision=None,
        calibration_heartbeat=timezone.now(),
    )  # running
    instrument_row_factory(
        status=Instrument.CALIBRATING, method_revision=None
    )  # queued, waiting for a worker
    instrument_row_factory(status=Instrument.FAILED, method_revision=None)
    instrument_row_factory(
        status=Instrument.FAILED, method_revision=cat.METHOD_REVISION
    )
    queued = []
    monkeypatch.setattr(
        calibration, "calibrate_instrument", SimpleNamespace(enqueue=queued.append)
    )

    _send_post_migrate()
    _send_post_migrate()

    assert sorted(queued) == sorted([outdated.pk, failed_old.pk, stopped.pk])


@pytest.mark.django_db
@pytest.mark.parametrize("situation", ["rolling-back", "behind-latest"])
def test_post_migrate_does_nothing_unless_migrated_to_the_latest(
    monkeypatch, instrument_row_factory, situation
):
    """Rolling back, or stopping short of the latest migration, queues nothing.

    The current Instrument model may not match the tables then.
    """
    from types import SimpleNamespace

    from django.db.migrations.executor import MigrationExecutor

    from experiments.cdi import calibration, cat

    instrument_row_factory(method_revision=cat.METHOD_REVISION - 1)
    queued = []
    monkeypatch.setattr(
        calibration, "calibrate_instrument", SimpleNamespace(enqueue=queued.append)
    )
    plan = []
    if situation == "rolling-back":
        from django.db.migrations import Migration

        plan = [
            (Migration("0023_remove_legacy_instrument_fields", "experiments"), True)
        ]
    else:
        monkeypatch.setattr(
            MigrationExecutor, "migration_plan", lambda self, targets: [object()]
        )

    _send_post_migrate(plan)

    assert queued == []


class TestFolderAdminActions:
    """Tests for the filer folder actions trimmed by ExperimentsConfig.ready()."""

    @pytest.fixture
    def folder_actions(self, rf, admin_user):
        """Return the action names the folder admin offers a superuser."""
        from django.contrib import admin
        from filer.models import Folder

        request = rf.get("/")
        request.user = admin_user
        return admin.site._registry[Folder].get_actions(request)

    @pytest.mark.parametrize(
        ("action", "offered"),
        [
            ("resize_images", False),
            ("delete_files_or_folders", True),
            ("move_files_and_folders", True),
            ("copy_files_and_folders", True),
            ("rename_files", True),
        ],
    )
    def test_resize_removed_others_kept(self, folder_actions, action, offered):
        """Resize overwrites originals in place, so it is not offered; the rest stay."""
        assert (action in folder_actions) is offered
