"""Unit tests for experiments/import_export.py."""

import io
import json
import zipfile

import pytest
from django.contrib.auth.models import Group, User
from django.core.files.base import ContentFile
from filer.models import Folder
from filer.models.filemodels import File as FilerFile
from filer.models.imagemodels import Image as FilerImage

from experiments.import_export import _resolve_media, export_to_zip, import_from_zip
from experiments.models import Experiment, Instrument, TrialItem

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _parse_zip(zip_bytes):
    buf = io.BytesIO(zip_bytes)
    zf = zipfile.ZipFile(buf, "r")
    return zf, json.loads(zf.read("experiment.json").decode())


def _make_experiments_root(db):
    folder, _ = Folder.objects.get_or_create(name="experiments", parent=None)
    return folder


class MockRequest:
    """Minimal stand-in for an ``HttpRequest`` exposing only ``.user``."""

    def __init__(self, user):
        """Store *user* as the request's user."""
        self.user = user


def _make_zip_with_media(files_meta):
    """Build a minimal ZIP containing media entries matching *files_meta*."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for meta in files_meta.values():
            zf.writestr(meta["zip_path"], b"content")
    buf.seek(0)
    return zipfile.ZipFile(buf, "r")


# ---------------------------------------------------------------------------
# _resolve_media tests
# ---------------------------------------------------------------------------


class TestResolveMedia:
    """Tests for the ``_resolve_media`` all-or-nothing reuse strategy."""

    @pytest.fixture(autouse=True)
    def _root(self, db):
        self.root, _ = Folder.objects.get_or_create(name="resolve-root", parent=None)

    @pytest.fixture
    def owner(self, db):
        from django.contrib.auth.models import User

        return User.objects.create_user(username="resolver", password="pass")

    @pytest.mark.django_db
    def test_empty_files_meta_returns_empty(self, owner):
        zf = _make_zip_with_media({})
        assert _resolve_media({}, self.root, "sub", zf, owner) == {}
        zf.close()

    @pytest.mark.django_db
    def test_all_found_reuses_existing(self, owner):
        existing = FilerFile(original_filename="a.csv", folder=self.root)
        existing.file.save("a.csv", ContentFile(b"data"), save=True)

        meta = {
            "99": {
                "original_filename": "a.csv",
                "zip_path": "media/99_a.csv",
                "is_image": False,
            }
        }
        zf = _make_zip_with_media(meta)
        result = _resolve_media(meta, self.root, "sub", zf, owner)
        zf.close()

        assert result == {"99": str(existing.pk)}

    @pytest.mark.django_db
    def test_all_found_in_subfolder_reuses(self, owner):
        sub, _ = Folder.objects.get_or_create(name="child", parent=self.root)
        existing = FilerFile(original_filename="b.csv", folder=sub)
        existing.file.save("b.csv", ContentFile(b"data"), save=True)

        meta = {
            "50": {
                "original_filename": "b.csv",
                "zip_path": "media/50_b.csv",
                "is_image": False,
            }
        }
        zf = _make_zip_with_media(meta)
        result = _resolve_media(meta, self.root, "target", zf, owner)
        zf.close()

        assert result == {"50": str(existing.pk)}

    @pytest.mark.django_db
    def test_missing_file_creates_all_fresh(self, owner):
        meta = {
            "10": {
                "original_filename": "x.csv",
                "zip_path": "media/10_x.csv",
                "is_image": False,
            },
            "20": {
                "original_filename": "y.csv",
                "zip_path": "media/20_y.csv",
                "is_image": False,
            },
        }
        zf = _make_zip_with_media(meta)
        result = _resolve_media(meta, self.root, "fresh", zf, owner)
        zf.close()

        assert set(result.keys()) == {"10", "20"}
        folder = Folder.objects.get(name="fresh", parent=self.root)
        for new_pk in result.values():
            obj = FilerFile.objects.get(pk=int(new_pk))
            assert obj.folder == folder
            assert obj.owner == owner

    @pytest.mark.django_db
    def test_partial_match_creates_all_fresh(self, owner):
        existing = FilerFile(original_filename="found.csv", folder=self.root)
        existing.file.save("found.csv", ContentFile(b"data"), save=True)

        meta = {
            "1": {
                "original_filename": "found.csv",
                "zip_path": "media/1_found.csv",
                "is_image": False,
            },
            "2": {
                "original_filename": "missing.csv",
                "zip_path": "media/2_missing.csv",
                "is_image": False,
            },
        }
        zf = _make_zip_with_media(meta)
        result = _resolve_media(meta, self.root, "partial", zf, owner)
        zf.close()

        assert set(result.keys()) == {"1", "2"}
        folder = Folder.objects.get(name="partial", parent=self.root)
        for new_pk in result.values():
            assert FilerFile.objects.get(pk=int(new_pk)).folder == folder

    @pytest.mark.django_db
    def test_image_files_create_filer_image(self, owner):
        meta = {
            "5": {
                "original_filename": "pic.png",
                "zip_path": "media/5_pic.png",
                "is_image": True,
            },
        }
        zf = _make_zip_with_media(meta)
        result = _resolve_media(meta, self.root, "imgs", zf, owner)
        zf.close()

        obj = FilerFile.objects.get(pk=int(result["5"]))
        assert isinstance(obj, FilerImage)


# ---------------------------------------------------------------------------
# Export tests
# ---------------------------------------------------------------------------


class TestExportToZip:
    """Tests for ``export_to_zip``."""

    @pytest.mark.django_db
    def test_export_produces_zip(
        self,
        experiment_factory,
        filer_file_factory,
        blockitem_factory,
        trialitem_factory,
    ):
        """Export returns valid ZIP bytes."""
        exp = experiment_factory()
        block = blockitem_factory()
        trial = trialitem_factory(blockitem=block)
        trial.visual_file = filer_file_factory("stim.mp4")
        trial.save()

        zip_bytes = export_to_zip(exp.pk)

        assert zip_bytes[:2] == b"PK"
        with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
            assert "experiment.json" in zf.namelist()

    @pytest.mark.django_db
    def test_export_json_structure(self, experiment_factory):
        """experiment.json contains all required top-level keys."""
        exp = experiment_factory()
        zf, data = _parse_zip(export_to_zip(exp.pk))
        zf.close()

        for key in (
            "experiment",
            "lists",
            "outerblocks",
            "innerblocks",
            "trials",
            "questions",
            "consentquestions",
            "media_files",
        ):
            assert key in data

    @pytest.mark.django_db
    def test_export_no_media_files(self, experiment_factory):
        """Experiment with no media → media_files is empty, no media/ entries."""
        exp = experiment_factory()
        zf, data = _parse_zip(export_to_zip(exp.pk))
        names = zf.namelist()
        zf.close()

        assert data["media_files"] == {}
        assert not any(n.startswith("media/") for n in names)

    @pytest.mark.django_db
    def test_export_bundles_trial_media(
        self,
        experiment_factory,
        listitem_factory,
        outerblock_factory,
        blockitem_factory,
        trialitem_factory,
        filer_file_factory,
    ):
        """audio_file and visual_file are bundled in the ZIP."""
        exp = experiment_factory()
        li = listitem_factory(experiment=exp)
        ob = outerblock_factory(listitem=li)
        block = blockitem_factory(outerblock=ob)
        trial = trialitem_factory(blockitem=block)
        audio = filer_file_factory("sound.wav")
        visual = filer_file_factory("img.png")
        trial.audio_file = audio
        trial.visual_file = visual
        trial.save()

        zf, data = _parse_zip(export_to_zip(exp.pk))
        names = zf.namelist()
        zf.close()

        assert str(audio.pk) in data["media_files"]
        assert str(visual.pk) in data["media_files"]
        assert any(f"_{audio.original_filename}" in n for n in names)
        assert any(f"_{visual.original_filename}" in n for n in names)

    @pytest.mark.django_db
    def test_export_no_instrument(self, experiment_factory):
        """Experiment without CDI instrument → no instrument package."""
        exp = experiment_factory()
        _, data = _parse_zip(export_to_zip(exp.pk))
        assert "instrument_package" not in data
        assert "instrument" not in data

    @pytest.mark.django_db
    def test_export_includes_the_instrument_package(
        self, experiment_factory, cdi_instrument
    ):
        """The instrument's .cdi.zip is bundled with its identity and max_length."""
        exp = experiment_factory()
        exp.instrument = cdi_instrument
        exp.save()

        zf, data = _parse_zip(export_to_zip(exp.pk))
        info = data["instrument_package"]
        bundled = zf.read(info["zip_path"])
        zf.close()

        with cdi_instrument.package.open("rb") as f:
            assert bundled == f.read()
        assert info["max_length"] == cdi_instrument.max_length
        assert info["identity"] == [
            "Norwegian",
            "WS",
            "production",
            cdi_instrument.data_hash,
            "1",
        ]
        assert "instrument" not in data
        assert data["media_files"] == {}

    @pytest.mark.django_db
    def test_export_loading_image(self, experiment_factory, filer_file_factory):
        """loading_image is bundled and marked is_image=True."""
        exp = experiment_factory()
        # Create a FilerImage for loading_image
        img_folder, _ = Folder.objects.get_or_create(name="experiments", parent=None)
        img = FilerImage(original_filename="loading.png", folder=img_folder)
        img.file.save("loading.png", ContentFile(b"\x89PNG"), save=True)
        exp.loading_image = img
        exp.save()

        zf, data = _parse_zip(export_to_zip(exp.pk))
        zf.close()

        pk_str = str(img.pk)
        assert pk_str in data["media_files"]
        assert data["media_files"][pk_str]["is_image"] is True


# ---------------------------------------------------------------------------
# Import tests
# ---------------------------------------------------------------------------


class TestImportFromZip:
    """Tests for ``import_from_zip``."""

    @pytest.fixture(autouse=True)
    def _experiments_root(self, db):
        self.experiments_root = _make_experiments_root(db)

    @pytest.fixture
    def request_user(self, db):
        return User.objects.create_user(username="importer", password="pass")

    @pytest.fixture
    def mock_request(self, request_user):
        return MockRequest(user=request_user)

    def _make_zip(self, exp, extra_setup=None):
        """Export exp to ZIP bytes (convenience wrapper)."""
        if extra_setup:
            extra_setup(exp)
        return export_to_zip(exp.pk)

    @pytest.mark.django_db
    def test_import_creates_experiment(self, experiment_factory, mock_request):
        """Importing a ZIP creates a new Experiment owned by the request user."""
        exp = experiment_factory(exp_name="Alpha")
        zip_bytes = export_to_zip(exp.pk)

        import_from_zip(mock_request, zip_bytes)

        assert Experiment.objects.count() == 2
        imported = Experiment.objects.filter(user=mock_request.user).first()
        assert imported is not None
        assert imported.exp_name == "Alpha copy"

    @pytest.mark.django_db
    def test_import_creates_filer_files_in_exp_folder(
        self,
        experiment_factory,
        listitem_factory,
        outerblock_factory,
        blockitem_factory,
        trialitem_factory,
        filer_file_factory,
        mock_request,
    ):
        """Filer files are created under experiments/<exp_name>/ when absent."""
        exp = experiment_factory(exp_name="TestExp")
        li = listitem_factory(experiment=exp)
        ob = outerblock_factory(listitem=li)
        block = blockitem_factory(outerblock=ob)
        trial = trialitem_factory(blockitem=block)
        trial.visual_file = filer_file_factory("cat.mp4")
        trial.save()

        zip_bytes = export_to_zip(exp.pk)

        # Delete original filer file so import must create a new one
        trial.visual_file.delete()

        import_from_zip(mock_request, zip_bytes)

        exp_folder = Folder.objects.get(name="TestExp", parent=self.experiments_root)
        created_file = FilerFile.objects.filter(
            original_filename="cat.mp4", folder=exp_folder
        ).first()
        assert created_file is not None
        assert created_file.owner == mock_request.user
        imported_trial = TrialItem.objects.exclude(pk=trial.pk).first()
        assert imported_trial.visual_file is not None
        assert imported_trial.visual_file.original_filename == "cat.mp4"

    @pytest.mark.django_db
    def test_import_reuses_file_in_experiments_root(
        self,
        experiment_factory,
        listitem_factory,
        outerblock_factory,
        blockitem_factory,
        trialitem_factory,
        mock_request,
    ):
        """File already in experiments/ root is reused — no duplicate created."""
        existing = FilerFile(original_filename="dog.mp4", folder=self.experiments_root)
        existing.file.save("dog.mp4", ContentFile(b"video"), save=True)
        before_count = FilerFile.objects.filter(original_filename="dog.mp4").count()

        exp = experiment_factory(exp_name="RootReuse")
        li = listitem_factory(experiment=exp)
        ob = outerblock_factory(listitem=li)
        block = blockitem_factory(outerblock=ob)
        trial = trialitem_factory(blockitem=block)
        trial.visual_file = existing
        trial.save()

        zip_bytes = export_to_zip(exp.pk)
        import_from_zip(mock_request, zip_bytes)

        assert (
            FilerFile.objects.filter(original_filename="dog.mp4").count()
            == before_count
        )

    @pytest.mark.django_db
    def test_import_reuses_file_in_exp_subfolder(
        self,
        experiment_factory,
        listitem_factory,
        outerblock_factory,
        blockitem_factory,
        trialitem_factory,
        mock_request,
    ):
        """File already in experiments/<exp_name>/ is reused — no duplicate."""
        sub_folder, _ = Folder.objects.get_or_create(
            name="SubReuse", parent=self.experiments_root
        )
        existing = FilerFile(original_filename="bird.wav", folder=sub_folder)
        existing.file.save("bird.wav", ContentFile(b"audio"), save=True)

        exp = experiment_factory(exp_name="SubReuse")
        li = listitem_factory(experiment=exp)
        ob = outerblock_factory(listitem=li)
        block = blockitem_factory(outerblock=ob)
        trial = trialitem_factory(blockitem=block)
        trial.audio_file = existing
        trial.save()

        zip_bytes = export_to_zip(exp.pk)
        before_count = FilerFile.objects.filter(original_filename="bird.wav").count()
        import_from_zip(mock_request, zip_bytes)

        assert (
            FilerFile.objects.filter(original_filename="bird.wav").count()
            == before_count
        )

    @pytest.mark.django_db
    def test_import_reuses_file_in_unrelated_subfolder(
        self,
        experiment_factory,
        listitem_factory,
        outerblock_factory,
        blockitem_factory,
        trialitem_factory,
        mock_request,
    ):
        """All files found under experiments/ (any subfolder) → all reused."""
        other_folder, _ = Folder.objects.get_or_create(
            name="other-stimuli", parent=self.experiments_root
        )
        existing = FilerFile(original_filename="stim.mp4", folder=other_folder)
        existing.file.save("stim.mp4", ContentFile(b"bytes"), save=True)

        exp = experiment_factory(exp_name="UnrelatedDir")
        li = listitem_factory(experiment=exp)
        ob = outerblock_factory(listitem=li)
        block = blockitem_factory(outerblock=ob)
        trial = trialitem_factory(blockitem=block)
        trial.visual_file = existing
        trial.save()

        zip_bytes = export_to_zip(exp.pk)
        before_count = FilerFile.objects.filter(original_filename="stim.mp4").count()
        import_from_zip(mock_request, zip_bytes)

        assert (
            FilerFile.objects.filter(original_filename="stim.mp4").count()
            == before_count
        )

    @pytest.mark.django_db
    def test_import_partial_match_creates_all_fresh(
        self,
        experiment_factory,
        listitem_factory,
        outerblock_factory,
        blockitem_factory,
        trialitem_factory,
        filer_file_factory,
        mock_request,
    ):
        """If any file is missing from experiments/, all files are created fresh."""
        exp = experiment_factory(exp_name="PartialMatch")
        li = listitem_factory(experiment=exp)
        ob = outerblock_factory(listitem=li)
        block = blockitem_factory(outerblock=ob)
        trial = trialitem_factory(blockitem=block)
        audio = filer_file_factory("audio.wav")
        visual = filer_file_factory("visual.mp4")
        trial.audio_file = audio
        trial.visual_file = visual
        trial.save()

        zip_bytes = export_to_zip(exp.pk)

        # Keep audio in experiments/ but delete visual — partial match.
        audio_in_root = FilerFile(
            original_filename="audio.wav", folder=self.experiments_root
        )
        audio_in_root.file.save("audio.wav", ContentFile(b"audio"), save=True)
        visual.delete()

        import_from_zip(mock_request, zip_bytes)

        # Both files should have been (re)created fresh under experiments/<exp_name>/.
        # The folder uses the original exp_name from the ZIP, not the copy-suffixed
        # name.
        exp_folder = Folder.objects.get(
            name="PartialMatch", parent=self.experiments_root
        )
        assert FilerFile.objects.filter(
            original_filename="audio.wav", folder=exp_folder
        ).exists()
        assert FilerFile.objects.filter(
            original_filename="visual.mp4", folder=exp_folder
        ).exists()

    @pytest.mark.django_db
    def test_import_duplicate_zip_renames_experiment(
        self, experiment_factory, mock_request
    ):
        """Importing the same ZIP twice creates two experiments with distinct names."""
        exp = experiment_factory(exp_name="DoubleImport")
        zip_bytes = export_to_zip(exp.pk)

        import_from_zip(mock_request, zip_bytes)
        import_from_zip(mock_request, zip_bytes)

        names = set(Experiment.objects.values_list("exp_name", flat=True))
        assert "DoubleImport" in names
        assert "DoubleImport copy" in names

    @pytest.mark.django_db
    def test_import_triple_zip_renames_incrementally(
        self, experiment_factory, mock_request
    ):
        """Third import appends 'copy 1' when 'copy' already exists."""
        exp = experiment_factory(exp_name="Triple")
        zip_bytes = export_to_zip(exp.pk)

        import_from_zip(mock_request, zip_bytes)
        import_from_zip(mock_request, zip_bytes)

        names = set(Experiment.objects.values_list("exp_name", flat=True))
        assert "Triple" in names
        assert "Triple copy" in names
        assert "Triple copy 1" in names

    @pytest.mark.django_db
    def test_import_duplicate_zip_no_duplicate_filer_files(
        self,
        experiment_factory,
        listitem_factory,
        outerblock_factory,
        blockitem_factory,
        trialitem_factory,
        filer_file_factory,
        mock_request,
    ):
        """Importing same ZIP twice does not duplicate filer files."""
        exp = experiment_factory(exp_name="NoDupFiles")
        li = listitem_factory(experiment=exp)
        ob = outerblock_factory(listitem=li)
        block = blockitem_factory(outerblock=ob)
        trial = trialitem_factory(blockitem=block)
        trial.visual_file = filer_file_factory("unique.mp4")
        trial.save()

        zip_bytes = export_to_zip(exp.pk)
        trial.visual_file.delete()

        import_from_zip(mock_request, zip_bytes)
        count_after_first = FilerFile.objects.filter(
            original_filename="unique.mp4"
        ).count()
        import_from_zip(mock_request, zip_bytes)
        count_after_second = FilerFile.objects.filter(
            original_filename="unique.mp4"
        ).count()

        assert count_after_first == count_after_second == 1

    @pytest.mark.django_db
    def test_import_null_media_fields(self, experiment_factory, mock_request):
        """ZIP with empty media_files imports successfully with null media fields."""
        exp = experiment_factory(exp_name="NullMedia")
        zip_bytes = export_to_zip(exp.pk)

        import_from_zip(mock_request, zip_bytes)

        imported = Experiment.objects.filter(
            user=mock_request.user, exp_name="NullMedia copy"
        ).first()
        assert imported is not None
        assert imported.loading_image is None

    @pytest.mark.django_db
    def test_import_missing_sharing_group_defaults_to_public(
        self, experiment_factory, mock_request
    ):
        """Sharing group absent on this instance → sharing defaults to public."""
        group = Group.objects.create(name="missing-group")
        exp = experiment_factory(exp_name="GroupShared")
        exp.sharing_option = Experiment.MEMBERSONLY
        exp.sharing_groups.set([group])
        exp.save()

        zip_bytes = export_to_zip(exp.pk)
        group.delete()

        import_from_zip(mock_request, zip_bytes)

        imported = Experiment.objects.filter(
            user=mock_request.user, exp_name="GroupShared copy"
        ).first()
        assert imported is not None
        assert imported.sharing_option == Experiment.PUBLIC
        assert imported.sharing_groups.count() == 0

    @pytest.mark.django_db
    def test_import_invalid_zip_raises(self, mock_request):
        """Non-ZIP bytes raise ValueError with a descriptive message."""
        with pytest.raises(ValueError, match="not a valid ZIP"):
            import_from_zip(mock_request, b"this is not a zip file")

    @pytest.mark.django_db
    def test_import_zip_missing_experiment_json_raises(self, mock_request):
        """ZIP without experiment.json raises ValueError with a descriptive message."""
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("other.txt", "irrelevant")
        with pytest.raises(ValueError, match=r"experiment\.json not found"):
            import_from_zip(mock_request, buf.getvalue())

    @pytest.mark.django_db
    def test_import_remaps_attention_getter_to_copied_trial(
        self,
        experiment_factory,
        listitem_factory,
        outerblock_factory,
        blockitem_factory,
        trialitem_factory,
        attention_getter_factory,
        mock_request,
    ):
        """Imported trials point at the imported attention getter, not the source."""
        exp = experiment_factory(exp_name="AGExp")
        outer = outerblock_factory(listitem=listitem_factory(experiment=exp))
        # Trial saved before its AG in pk order, so a naive loop would miss the map
        trial = trialitem_factory(blockitem=blockitem_factory(outerblock=outer))
        ag = attention_getter_factory(trial)

        import_from_zip(mock_request, export_to_zip(exp.pk))

        copy = TrialItem.objects.get(
            blockitem__outerblockitem__listitem__experiment__exp_name="AGExp copy",
            label=trial.label,
        )
        assert copy.attention_getter.label == "AG"
        assert copy.attention_getter.pk != ag.pk
        assert (
            copy.attention_getter.blockitem.outerblockitem.listitem.experiment.exp_name
            == "AGExp copy"
        )

    @pytest.mark.django_db
    @pytest.mark.parametrize(
        "old_fields,expected",
        [
            pytest.param({"is_calibration": True}, "CAL", id="old-calibration"),
            pytest.param(
                {"is_attention_getter": True}, "AG", id="old-attention-getter"
            ),
            pytest.param(
                {"is_calibration": True, "is_attention_getter": True},
                "AG",
                id="old-both-prefers-attention-getter",
            ),
            pytest.param(
                {"is_calibration": False, "is_attention_getter": False},
                "REG",
                id="old-both-false",
            ),
            pytest.param({}, "REG", id="no-keys"),
        ],
    )
    def test_import_maps_old_flags_to_trial_type(
        self,
        experiment_factory,
        listitem_factory,
        outerblock_factory,
        blockitem_factory,
        trialitem_factory,
        mock_request,
        old_fields,
        expected,
    ):
        """Exports from before trial_type map the old flags onto it."""
        exp = experiment_factory(exp_name="OldFlags")
        outer = outerblock_factory(listitem=listitem_factory(experiment=exp))
        trialitem_factory(blockitem=blockitem_factory(outerblock=outer))
        zf = zipfile.ZipFile(io.BytesIO(export_to_zip(exp.pk)))
        raw = json.loads(zf.read("experiment.json"))
        for t in raw["trials"]:
            del t["fields"]["trial_type"]
            t["fields"].update(old_fields)
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as out:
            for name in zf.namelist():
                data = json.dumps(raw) if name == "experiment.json" else zf.read(name)
                out.writestr(name, data)

        import_from_zip(mock_request, buf.getvalue())

        copy = TrialItem.objects.get(
            blockitem__outerblockitem__listitem__experiment__exp_name="OldFlags copy"
        )
        assert copy.trial_type == expected


@pytest.mark.django_db
class TestImportInstrumentPackage:
    """Importing experiments that use a CDI instrument."""

    @staticmethod
    def _request(name, can_add_instruments):
        from django.contrib.auth.models import Permission

        user = User.objects.create_user(username=name, password="pass")
        if can_add_instruments:
            user.user_permissions.add(Permission.objects.get(codename="add_instrument"))
        return MockRequest(user=User.objects.get(pk=user.pk))

    @staticmethod
    def _export_with(experiment_factory, instrument, name):
        exp = experiment_factory(exp_name=name)
        exp.instrument = instrument
        exp.num_words = instrument.max_length
        exp.save()
        return export_to_zip(exp.pk)

    @staticmethod
    def _imported(name):
        return Experiment.objects.get(exp_name=f"{name} copy")

    def test_registered_instrument_is_reused(self, experiment_factory, cdi_instrument):
        """An instrument already on this server is linked, not added again."""
        zip_bytes = self._export_with(experiment_factory, cdi_instrument, "Reuse")
        before = Instrument.objects.count()

        warnings = import_from_zip(self._request("u1", False), zip_bytes)

        assert warnings == []
        assert Instrument.objects.count() == before
        assert self._imported("Reuse").instrument == cdi_instrument

    def test_missing_instrument_is_registered(
        self, experiment_factory, package_variant, cdi_instrument
    ):
        """A build not on this server is registered from the bundled package.

        Other builds of the same instrument on the server are pointed out.
        """
        from experiments.cdi import package as cdi_package

        source = cdi_package.register(package_variant("import"), "src.cdi.zip", 5)
        zip_bytes = self._export_with(experiment_factory, source, "Fresh")
        Experiment.objects.filter(instrument=source).update(instrument=None)
        source.delete()

        warnings = import_from_zip(self._request("u2", True), zip_bytes)

        instrument = self._imported("Fresh").instrument
        assert warnings == [
            f"Another build of this CDI is already on this server: {cdi_instrument}"
            " (script version 1). This experiment uses the build it was exported"
            f" with: {instrument} (script version import)."
        ]
        assert instrument.script_version == "import"
        assert instrument.max_length == 5
        assert instrument.status == Instrument.READY

    def test_missing_instrument_needs_the_add_permission(
        self, experiment_factory, package_variant
    ):
        """Without permission to add instruments, the import stops with a reason."""
        from experiments.cdi import package as cdi_package

        source = cdi_package.register(package_variant("no-perm"), "src.cdi.zip", 5)
        zip_bytes = self._export_with(experiment_factory, source, "NoPerm")
        Experiment.objects.filter(instrument=source).update(instrument=None)
        source.delete()

        with pytest.raises(ValueError, match="permission to add instruments"):
            import_from_zip(self._request("u3", False), zip_bytes)

        assert not Experiment.objects.filter(exp_name="NoPerm copy").exists()

    def test_old_export_imports_without_its_instrument(self, experiment_factory):
        """Exports with the old 14 CSVs import with no instrument and a warning."""
        exp = experiment_factory(exp_name="Legacy")
        zf, data = _parse_zip(export_to_zip(exp.pk))
        zf.close()
        data["experiment"][0]["fields"].update(assess_type="COMP", instrument=999)
        data["instrument"] = [
            {
                "model": "experiments.instrument",
                "pk": 999,
                "fields": {"instr_name": "old-instr", "words_list": 501},
            }
        ]
        data["media_files"] = {
            "501": {
                "original_filename": "words.csv",
                "zip_path": "media/501_words.csv",
                "is_image": False,
                "source": "instrument",
            }
        }
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as out:
            out.writestr("experiment.json", json.dumps(data))
            out.writestr("media/501_words.csv", "word_id,word\n1,au\n")

        warnings = import_from_zip(self._request("u4", True), buf.getvalue())

        assert warnings == [
            "This export uses the old CDI instrument format. Choose an instrument"
            " for the experiment."
        ]
        assert self._imported("Legacy").instrument is None
        assert not FilerFile.objects.filter(original_filename="words.csv").exists()

    def test_corrupt_bundled_package_stops_the_import(
        self, experiment_factory, cdi_instrument
    ):
        """A bundled package that fails validation stops the import with the reason."""
        zf, data = _parse_zip(
            self._export_with(experiment_factory, cdi_instrument, "Corrupt")
        )
        zf.close()
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as out:
            out.writestr("experiment.json", json.dumps(data))
            out.writestr(data["instrument_package"]["zip_path"], b"not a package")

        with pytest.raises(ValueError, match="bundled CDI instrument can't be used"):
            import_from_zip(self._request("u5", True), buf.getvalue())

    @pytest.mark.parametrize("can_add", [True, False], ids=["extends", "warns"])
    def test_longer_test_than_the_matched_instrument_is_calibrated_for(
        self, experiment_factory, cdi_instrument, can_add
    ):
        """A matched build calibrated for fewer items is extended, or the user told."""
        exp = experiment_factory(exp_name="Longer")
        exp.instrument = cdi_instrument
        exp.num_words = 12
        exp.save()
        zip_bytes = export_to_zip(exp.pk)

        warnings = import_from_zip(self._request(f"u6{can_add}", can_add), zip_bytes)

        cdi_instrument.refresh_from_db()
        assert len(warnings) == 1
        assert "calibrated for up to 10 items" in warnings[0]
        assert "uses 12" in warnings[0]
        if can_add:
            assert "being extended" in warnings[0]
            assert cdi_instrument.max_length == 12
            assert cdi_instrument.status == Instrument.READY
        else:
            assert "extend it on the instrument page" in warnings[0]
            assert cdi_instrument.max_length == 10
