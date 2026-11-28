"""Fixtures for experiments app tests."""

import datetime
import io
import json
import pathlib
import uuid
import zipfile

import pytest
from django.contrib.auth.models import Group, User
from django.core.files.base import ContentFile
from filer.models.filemodels import File as FilerFile

from experiments import models as exp_models


def pytest_configure(config):
    """Run background tasks inline, so tests need no worker.

    Django may already have built the task backend (importing the admin defines a task),
    so announce the change to reset it, as override_settings would.
    """
    from django.conf import settings
    from django.core.signals import setting_changed

    settings.TASKS = {
        "default": {"BACKEND": "django.tasks.backends.immediate.ImmediateBackend"}
    }
    setting_changed.send(sender=None, setting="TASKS", value=settings.TASKS, enter=True)


@pytest.fixture(autouse=True)
def _captcha_disabled_by_default(settings):
    """Disable CAPTCHA unless a test opts in via override_settings.

    Prevents whatever real CAPTCHA_PROVIDER/keys are set in the developer's
    .env from leaking into tests that don't expect a challenge.
    """
    settings.CAPTCHA_PROVIDER = "none"


@pytest.fixture(autouse=True)
def _fast_password_hashing(settings):
    """Use a fast hasher; the default PBKDF2 costs ~0.7 s per user created."""
    settings.PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]


@pytest.fixture(autouse=True, scope="session")
def _tmp_media(tmp_path_factory):
    """Redirect filer file storage to a temp directory, auto-cleaned after session."""
    from django.conf import settings

    media = str(tmp_path_factory.mktemp("media"))
    orig_media_root = settings.MEDIA_ROOT
    settings.MEDIA_ROOT = media

    # Filer uses its own PublicFileSystemStorage / PrivateFileSystemStorage
    # singletons (configured via FILER_STORAGES), not Django's default_storage.
    # Patch those directly.
    from filer.models.filemodels import File as _FilerFile

    _sentinel = _FilerFile(original_filename="")
    storages = _sentinel.file.storages
    originals = {}
    for key, storage in storages.items():
        originals[key] = storage._location
        storage._location = f"{media}/{key}"
        storage.__dict__.pop("base_location", None)
        storage.__dict__.pop("location", None)

    yield

    settings.MEDIA_ROOT = orig_media_root
    for key, storage in storages.items():
        storage._location = originals[key]
        storage.__dict__.pop("base_location", None)
        storage.__dict__.pop("location", None)


_CDI_PACKAGE = (
    pathlib.Path(__file__).parent
    / "data"
    / "norwegian-ws-production-package"
    / "norwegian-ws-production-fixture.cdi.zip"
)


@pytest.fixture(scope="session")
def fixture_package_bytes():
    """Bytes of the small Norwegian WS production package (ages 22-24, 240 children)."""
    return _CDI_PACKAGE.read_bytes()


@pytest.fixture(scope="session")
def cdi_instrument(
    django_db_setup, django_db_blocker, _tmp_media, fixture_package_bytes
):
    """The fixture package registered and calibrated for 5-10 items.

    Session-scoped: registered and calibrated once (the immediate task backend runs the
    calibration inline). Tests that change it must do so inside their own transaction.
    """
    from experiments.cdi import package as cdi_package

    with django_db_blocker.unblock():
        instrument = cdi_package.register(
            fixture_package_bytes, "norwegian-ws-production-fixture.cdi.zip", 10
        )
        instrument.refresh_from_db()
        return instrument


@pytest.fixture
def package_variant(fixture_package_bytes):
    """The fixture package with another script version: a new build to register."""

    def _variant(script_version="variant"):
        src = zipfile.ZipFile(io.BytesIO(fixture_package_bytes))
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as dst:
            for name in src.namelist():
                content = src.read(name)
                if name == "instrument.json":
                    meta = json.loads(content)
                    meta["script_version"] = script_version
                    content = json.dumps(meta).encode()
                dst.writestr(name, content)
        return buf.getvalue()

    return _variant


@pytest.fixture
def instrument_row_factory(db):
    """Create package-style Instrument rows (no package file) with given fields."""

    def _create(**fields):
        values = {
            "instr_name": "Norwegian WS production",
            "language": "Norwegian",
            "form": "WS",
            "measure": "production",
            "data_hash": uuid.uuid4().hex * 2,
            "script_version": "1",
            "n_words": 731,
            "age_min": 22,
            "age_max": 24,
            "wordbank_retrieved": datetime.date(2026, 11, 27),
            "max_length": 10,
            "status": exp_models.Instrument.READY,
            "method_revision": 1,
        }
        values.update(fields)
        return exp_models.Instrument.objects.create(**values)

    return _create


CDI_PARTICIPATION_DATE = datetime.datetime(2026, 6, 12, 12, 0, tzinfo=datetime.UTC)


@pytest.fixture
def cdi_subject_factory(db, user, cdi_instrument):
    """Create a CDI participant with age and sex answers and CDI results.

    ``answers`` are (item index, response) pairs for the fixture instrument's words.
    ``age`` is in months on the participation date.
    """
    from experiments.cdi import package as cdi_package

    package = cdi_package.load(cdi_instrument)

    def _create(
        answers=(),
        age=23,
        sex="female",
        choices="female, male",
        num_words=10,
        with_list=False,
    ):
        experiment = exp_models.Experiment.objects.create(
            user=user, exp_name="cdi", instrument=cdi_instrument, num_words=num_words
        )
        listitem = experiment.listitem_set.create(list_name="L1")
        if not with_list:
            listitem.delete()
            listitem = None
        subject = exp_models.SubjectData.objects.create(
            id=str(uuid.uuid4()),
            experiment=experiment,
            listitem=listitem,
            participant_id=1,
        )
        exp_models.SubjectData.objects.filter(pk=subject.pk).update(
            created=CDI_PARTICIPATION_DATE
        )
        subject.refresh_from_db()
        dob = CDI_PARTICIPATION_DATE.date() - datetime.timedelta(
            days=round(age * 365 / 12)
        )
        for position, (question_type, text, answer_model, body) in enumerate(
            [
                (
                    exp_models.Question.AGE,
                    "Date of birth",
                    exp_models.AnswerText,
                    dob.isoformat(),
                ),
                (exp_models.Question.SEX, "Sex", exp_models.AnswerRadio, sex),
            ],
            start=1,
        ):
            question = exp_models.Question.objects.create(
                experiment=experiment,
                text=text,
                question_type=question_type,
                choices=choices if question_type == exp_models.Question.SEX else "",
                required=True,
                position=position,
            )
            answer_model.objects.create(
                question=question, subject_data=subject, body=body
            )
        for item, response in answers:
            exp_models.CdiResult.objects.create(
                subject=subject,
                given_label=package.words[item],
                word_id=package.word_ids[item],
                response=response,
            )
        return subject

    return _create


_NORWEGIAN_WS = pathlib.Path(__file__).parent / "data" / "norwegian-ws-production"
_NORWEGIAN_WS_FILES = {
    "words_list": "word_list-norwegian-ws-production.csv",
    "irt_params": "irt_parameters-norwegian-ws.csv",
    "f_lm_np_mean": "np_m-female-norwegian-ws.csv",
    "f_lm_np_sd": "np_sd-female-norwegian-ws.csv",
    "f_lm_p_mean": "p_m-female-norwegian-ws.csv",
    "f_lm_p_sd": "p_sd-female-norwegian-ws.csv",
    "f_bmin": "bmin-female-norwegian-ws.csv",
    "f_slope": "slope-female-norwegian-ws.csv",
    "m_lm_np_mean": "np_m-male-norwegian-ws.csv",
    "m_lm_np_sd": "np_sd-male-norwegian-ws.csv",
    "m_lm_p_mean": "p_m-male-norwegian-ws.csv",
    "m_lm_p_sd": "p_sd-male-norwegian-ws.csv",
    "m_bmin": "bmin-male-norwegian-ws.csv",
    "m_slope": "slope-male-norwegian-ws.csv",
}


def _make_filer_file(filename):
    """Create a minimal filer File object for tests that don't read file content."""
    f = FilerFile(original_filename=filename)
    f.file.save(filename, ContentFile(b""), save=True)
    return f


@pytest.fixture
def filer_file_factory(db):
    """Return a factory that creates saved filer File objects by filename."""

    def _create(filename):
        return _make_filer_file(filename)

    return _create


@pytest.fixture
def user(db):
    """Create a basic user for experiments that require a user."""
    return User.objects.create_user(username="testuser", password="pass")


@pytest.fixture
def group(db):
    """Create a basic Group for tests that require group membership."""
    return Group.objects.create(name="testgroup")


@pytest.fixture(scope="session")
def real_instrument(django_db_setup, django_db_blocker, _tmp_media):
    """Instrument backed by the real Norwegian WS production CSV files.

    Session-scoped: the instrument row and its filer files are created once
    and reused across all tests. No test mutates this fixture.
    """
    with django_db_blocker.unblock():

        def _filer(csv_filename):
            content = (_NORWEGIAN_WS / csv_filename).read_bytes()
            f = FilerFile(original_filename=csv_filename)
            f.file.save(csv_filename, ContentFile(content), save=True)
            return f

        return exp_models.Instrument.objects.create(
            instr_name="norwegian-ws-prod",
            **{field: _filer(csv) for field, csv in _NORWEGIAN_WS_FILES.items()},
        )


@pytest.fixture
def instrument_factory(db):
    """Create simple Instrument instances with placeholder filer File objects."""

    def _create(instr_name="instr1"):
        return exp_models.Instrument.objects.create(
            instr_name=instr_name,
            words_list=_make_filer_file("words.csv"),
            irt_params=_make_filer_file("irt.csv"),
            f_lm_np_mean=_make_filer_file("f_np_mean.csv"),
            f_lm_np_sd=_make_filer_file("f_np_sd.csv"),
            f_lm_p_mean=_make_filer_file("f_p_mean.csv"),
            f_lm_p_sd=_make_filer_file("f_p_sd.csv"),
            f_bmin=_make_filer_file("f_bmin.csv"),
            f_slope=_make_filer_file("f_slope.csv"),
            m_lm_np_mean=_make_filer_file("m_np_mean.csv"),
            m_lm_np_sd=_make_filer_file("m_np_sd.csv"),
            m_lm_p_mean=_make_filer_file("m_p_mean.csv"),
            m_lm_p_sd=_make_filer_file("m_p_sd.csv"),
            m_bmin=_make_filer_file("m_bmin.csv"),
            m_slope=_make_filer_file("m_slope.csv"),
        )

    return _create


@pytest.fixture
def experiment_factory(db, user):
    """Minimal experiment factory.

    Many fields have defaults in the model.
    Usage: experiment_factory(exp_name='My exp')
    """

    def _create(exp_name="Test Experiment"):
        return exp_models.Experiment.objects.create(user=user, exp_name=exp_name)

    return _create


@pytest.fixture
def listitem_factory(db, experiment_factory):
    """Return a factory that creates ListItem instances."""

    def _create(list_name="L1", experiment=None, exclude_list=False):
        if experiment is None:
            experiment = experiment_factory()
        return exp_models.ListItem.objects.create(
            experiment=experiment, list_name=list_name, exclude_list=exclude_list
        )

    return _create


@pytest.fixture
def outerblock_factory(db, listitem_factory):
    """Return a factory that creates OuterBlockItem instances."""

    def _create(listitem=None, outer_block_name="Outer", position=1):
        if listitem is None:
            listitem = listitem_factory()
        return exp_models.OuterBlockItem.objects.create(
            listitem=listitem, outer_block_name=outer_block_name, position=position
        )

    return _create


@pytest.fixture
def blockitem_factory(db, outerblock_factory):
    """Return a factory that creates BlockItem instances."""

    def _create(outerblock=None, label="Block", position=1):
        if outerblock is None:
            outerblock = outerblock_factory()
        return exp_models.BlockItem.objects.create(
            outerblockitem=outerblock, label=label, position=position
        )

    return _create


@pytest.fixture
def trialitem_factory(db, blockitem_factory):
    """Return a factory that creates TrialItem instances."""

    def _create(blockitem=None, label="Trial", code="C1", position=1):
        if blockitem is None:
            blockitem = blockitem_factory()
        return exp_models.TrialItem.objects.create(
            blockitem=blockitem,
            label=label,
            code=code,
            max_duration=1000,
            position=position,
        )

    return _create


@pytest.fixture
def attention_getter_factory(blockitem_factory, trialitem_factory):
    """Return a factory for a flagged attention getter in a new block of a trial's list.

    By default the trial is linked to it with a dwell check.
    Usage: attention_getter_factory(trial, label="AG", min_dwell_time=500, link=True)
    """

    def _create(trial, label="AG", min_dwell_time=500, link=True):
        block = blockitem_factory(
            outerblock=trial.blockitem.outerblockitem,
            label=f"{label} block",
            position=99,
        )
        ag = trialitem_factory(blockitem=block, label=label, code=label)
        ag.trial_type = "AG"
        ag.save()
        if link:
            trial.attention_getter, trial.min_dwell_time = ag, min_dwell_time
            trial.save()
        return ag

    return _create


@pytest.fixture
def subjectdata_factory(db, experiment_factory, listitem_factory):
    """Return a factory that creates SubjectData instances."""

    def _create(subject_id=None, experiment=None, listitem=None, participant_id=1):
        if experiment is None:
            experiment = experiment_factory()
        if listitem is None:
            listitem = listitem_factory(experiment=experiment)
        if subject_id is None:
            subject_id = str(uuid.uuid4())
        return exp_models.SubjectData.objects.create(
            id=subject_id,
            participant_id=participant_id,
            experiment=experiment,
            listitem=listitem,
        )

    return _create


@pytest.fixture
def trialresult_factory(db, subjectdata_factory, trialitem_factory):
    """Return a factory that creates TrialResult instances."""

    def _create(subject=None, trialitem=None, webcam_name=None):
        if subject is None:
            subject = subjectdata_factory()
        if trialitem is None:
            trialitem = trialitem_factory()
        tr = exp_models.TrialResult.objects.create(subject=subject, trialitem=trialitem)
        if webcam_name:
            # assign a file-like name to test filename property / delete behaviour
            tr.webcam_file.name = webcam_name
            tr.save(update_fields=["webcam_file"])
        return tr

    return _create


@pytest.fixture
def question_factory(db, experiment_factory):
    """Return a factory that creates Question instances."""

    def _create(
        text="Q",
        required=False,
        experiment=None,
        question_type=exp_models.Question.TEXT,
        choices="",
        position=1,
    ):
        if experiment is None:
            experiment = experiment_factory()
        return exp_models.Question.objects.create(
            text=text,
            required=required,
            experiment=experiment,
            question_type=question_type,
            choices=choices,
            position=position,
        )

    return _create


@pytest.fixture
def consent_question_factory(db, experiment_factory):
    """Return a factory that creates ConsentQuestion instances."""

    def _create(text="Consent?", experiment=None, position=1):
        if experiment is None:
            experiment = experiment_factory()
        return exp_models.ConsentQuestion.objects.create(
            text=text, experiment=experiment, position=position
        )

    return _create
