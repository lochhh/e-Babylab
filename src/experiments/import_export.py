"""Export and import experiments as ZIP archives bundling all media files."""

import io
import json
import os
import zipfile
from typing import Any

from django.contrib.auth.models import Group
from django.core import serializers
from django.core.files.base import ContentFile
from django.db.models import Q
from django.http import HttpRequest
from django.utils import timezone
from filer.models import Folder
from filer.models.filemodels import File as FilerFile
from filer.models.imagemodels import Image as FilerImage

from .cdi import calibration
from .cdi import package as cdi_package
from .models import (
    BlockItem,
    ConsentQuestion,
    Experiment,
    Instrument,
    ListItem,
    OuterBlockItem,
    Question,
    TrialItem,
)

# Filer fields on TrialItem and Experiment that are bundled in the ZIP.
_TRIAL_FILE_FIELDS = ("audio_file", "visual_file")


def export_to_zip(experiment_id: Any) -> bytes:
    """Bundle an experiment's full hierarchy and all referenced media files into a ZIP.

    The returned archive contains:
    - ``experiment.json``: serialized experiment hierarchy plus a ``media_files``
      metadata dict mapping filer PKs to file metadata.
    - ``media/<pk>_<filename>``: raw bytes of every referenced filer file (audio,
      visual and loading image).
    - ``instrument/<package>.cdi.zip``: the CDI instrument's package, if any, described
      by ``instrument_package`` in ``experiment.json`` (its path, ``max_length`` and
      identity).

    Args:
        experiment_id: Primary key of the :class:`~experiments.models.Experiment`
            to export.

    Returns:
        ZIP archive as raw bytes.

    """
    experiment = Experiment.objects.get(pk=experiment_id)
    lists = ListItem.objects.filter(experiment=experiment_id)
    outerblocks = OuterBlockItem.objects.filter(listitem__experiment=experiment_id)
    innerblocks = BlockItem.objects.filter(
        outerblockitem__listitem__experiment=experiment_id
    )
    trials = TrialItem.objects.filter(
        blockitem__outerblockitem__listitem__experiment=experiment_id
    )
    questions = Question.objects.filter(experiment=experiment_id)
    consentquestions = ConsentQuestion.objects.filter(experiment=experiment_id)

    json_data = {
        "experiment": json.loads(serializers.serialize("json", [experiment])),
        "lists": json.loads(serializers.serialize("json", lists)),
        "outerblocks": json.loads(serializers.serialize("json", outerblocks)),
        "innerblocks": json.loads(serializers.serialize("json", innerblocks)),
        "trials": json.loads(serializers.serialize("json", trials)),
        "questions": json.loads(serializers.serialize("json", questions)),
        "consentquestions": json.loads(serializers.serialize("json", consentquestions)),
    }

    instrument = experiment.instrument
    if instrument is not None:
        json_data["instrument_package"] = {
            "zip_path": f"instrument/{os.path.basename(instrument.package.name)}",
            "max_length": instrument.max_length,
            "identity": [
                instrument.language,
                instrument.form,
                instrument.measure,
                instrument.data_hash,
                instrument.script_version,
            ],
        }

    # Collect unique filer objects referenced by this experiment.
    # Each entry is (filer_obj, source); "instrument" only appears in old exports.
    filer_objects: dict[str, tuple[FilerFile, str]] = {}

    def _collect(filer_obj: FilerFile | None, source: str = "experiment") -> None:
        if filer_obj is not None:
            filer_objects[str(filer_obj.pk)] = (filer_obj, source)

    _collect(experiment.loading_image)
    for trial in trials:
        _collect(trial.audio_file)
        _collect(trial.visual_file)

    media_files = {
        pk: {
            "original_filename": obj.original_filename,
            "zip_path": f"media/{pk}_{obj.original_filename}",
            "is_image": isinstance(obj, FilerImage),
            "source": source,
        }
        for pk, (obj, source) in filer_objects.items()
    }
    json_data["media_files"] = media_files

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("experiment.json", json.dumps(json_data))
        for pk, (obj, _) in filer_objects.items():
            obj.file.open("rb")
            try:
                zf.writestr(media_files[pk]["zip_path"], obj.file.read())
            finally:
                obj.file.close()
        if instrument is not None:
            with instrument.package.open("rb") as package_file:
                zf.writestr(
                    json_data["instrument_package"]["zip_path"], package_file.read()
                )

    return buf.getvalue()


def _deserialize(objects: list) -> Any:
    """Deserialize exported objects, ignoring fields this version no longer has."""
    return serializers.deserialize("json", json.dumps(objects), ignorenonexistent=True)


def _remap_fk(obj: Any, field_name: str, pk_map: dict) -> None:
    """Set obj.<field_name>_id to pk_map[old_value], handling type mismatches."""
    fk_attr = f"{field_name}_id"
    old_val = getattr(obj, fk_attr)
    if old_val is None:
        return
    new_val = pk_map.get(old_val)
    if new_val is None:
        new_val = pk_map.get(str(old_val))
    if new_val is not None:
        setattr(obj, fk_attr, new_val)


def _resolve_media(
    files_meta: dict,
    search_root: Folder,
    target_name: str,
    zip_file: zipfile.ZipFile,
    owner: Any,
) -> dict[str, str]:
    """Return ``{old_pk: new_pk}`` — reuse all existing files or create all fresh.

    Uses an all-or-nothing strategy: if every file in *files_meta* already
    exists under *search_root* (or a direct subfolder), all are reused.  If
    any single file is absent, every file is (re)created fresh under
    ``<search_root>/<target_name>/``.
    """
    if not files_meta:
        return {}
    found: dict[str, FilerFile] = {}
    for old_pk, meta in files_meta.items():
        obj = (
            FilerFile.objects.filter(original_filename=meta["original_filename"])
            .filter(Q(folder=search_root) | Q(folder__parent=search_root))
            .first()
        )
        if obj is None:
            break
        found[old_pk] = obj
    else:
        return {pk: str(obj.pk) for pk, obj in found.items()}

    folder, _ = Folder.objects.get_or_create(
        name=target_name,
        parent=search_root,
        defaults={"owner": owner},
    )
    pk_map: dict[str, str] = {}
    for old_pk, meta in files_meta.items():
        filename = meta["original_filename"]
        file_bytes = zip_file.read(meta["zip_path"])
        filer_obj = (
            FilerImage(
                original_filename=filename,
                folder=folder,
                owner=owner,
            )
            if meta["is_image"]
            else FilerFile(
                original_filename=filename,
                folder=folder,
                owner=owner,
            )
        )
        filer_obj.file.save(filename, ContentFile(file_bytes), save=True)
        pk_map[old_pk] = str(filer_obj.pk)
    return pk_map


OLD_INSTRUMENT_WARNING = (
    "This export uses the old CDI instrument format. Choose an instrument for the"
    " experiment."
)


def _build_label(instrument: Any) -> str:
    return f"{instrument} (script version {instrument.script_version})"


def _ensure_length(
    request: HttpRequest, instrument: Any, num_words: int | None
) -> list[str]:
    """Extend a matched instrument's calibration to the experiment's test length.

    Without permission to add instruments, only warn: estimates stay pending until
    someone extends it.
    """
    calibrated = instrument.max_length
    if not num_words or num_words <= calibrated:
        return []
    label = _build_label(instrument)
    if not request.user.has_perm("experiments.add_instrument"):
        return [
            f"{label} is calibrated for up to {calibrated} items but this experiment"
            f" uses {num_words}. Ask someone who can add instruments to extend it on"
            " the instrument page; until then, CDI estimates stay pending."
        ]
    instrument.max_length = min(num_words, instrument.n_words)
    instrument.save(update_fields=["max_length"])
    calibration.queue_calibration(instrument)
    return [
        f"{label} was calibrated for up to {calibrated} items and this experiment"
        f" uses {num_words}, so its calibration is being extended."
    ]


def _import_instrument(
    request: HttpRequest, data: bytes, info: dict, num_words: int | None
) -> tuple[int, list[str]]:
    """Return the bundled instrument's pk, registering it if it's new here.

    Also returns warnings: other builds of the same CDI on this server, and a
    calibration too short for the experiment's test length.
    """
    try:
        package = cdi_package.read_package(data)
    except cdi_package.PackageError as exc:
        raise ValueError(f"The bundled CDI instrument can't be used: {exc}") from exc
    existing = cdi_package.find_registered(package)
    if existing:
        return existing.pk, _ensure_length(request, existing, num_words)
    if not request.user.has_perm("experiments.add_instrument"):
        raise ValueError(
            "This experiment uses a CDI instrument that isn't on this server, and"
            " you don't have permission to add instruments."
        )
    filename = os.path.basename(info["zip_path"])
    language, form, measure, *_ = package.identity
    others = list(
        Instrument.objects.filter(language=language, form=form, measure=measure)
    )
    instrument = cdi_package.register(data, filename, info.get("max_length"))
    warnings = [
        f"Another build of this CDI is already on this server: {_build_label(other)}."
        f" This experiment uses the build it was exported with:"
        f" {_build_label(instrument)}."
        for other in others
    ]
    return instrument.pk, warnings + _ensure_length(request, instrument, num_words)


def import_from_zip(request: HttpRequest, zip_bytes: bytes) -> list[str]:
    """Recreate an experiment from a ZIP produced by :func:`export_to_zip`.

    On import:

    - Experiment media files (audio, visual, loading image) are checked
      against the ``experiments/`` root folder and all its direct subfolders.
      If **all** files are found, they are reused as-is.  If **any** file is
      missing, every file is (re)created fresh under ``experiments/<exp_name>/``.
    - A bundled CDI instrument package is matched by its build (language, form,
      measure, data hash, script version). A registered one is reused; otherwise it is
      registered and calibrated, which needs the add permission on instruments.
    - Exports in the old 14-CSV instrument format import without an instrument.
    - If an experiment with the same name already exists on this instance, the
      imported experiment is renamed with a ``copy`` suffix
      (e.g. ``My Experiment copy``, ``My Experiment copy 1``, …).
    - The imported experiment is assigned to ``request.user``.

    Args:
        request: The current HTTP request; ``request.user`` becomes the owner of
            the imported experiment.
        zip_bytes: Raw bytes of a ZIP archive previously produced by
            :func:`export_to_zip`.

    Returns:
        Warnings for the user, e.g. that an old-format instrument was left out.

    Raises:
        ValueError: If the archive is invalid, or its instrument can't be added.

    """
    buf = io.BytesIO(zip_bytes)
    try:
        zip_file = zipfile.ZipFile(buf, "r")
    except zipfile.BadZipFile as exc:
        raise ValueError("The uploaded file is not a valid ZIP archive.") from exc

    with zip_file:
        try:
            raw = json.loads(zip_file.read("experiment.json").decode("utf-8"))
        except KeyError as exc:
            raise ValueError(
                "Invalid experiment archive: experiment.json not found in the ZIP."
            ) from exc

        exp_name = raw["experiment"][0]["fields"]["exp_name"]
        media_files = raw.get("media_files", {})
        warnings = []

        # Step 1: Find or register the CDI instrument, before anything is created.
        new_instr_pk = None
        package_info = raw.get("instrument_package")
        if package_info:
            new_instr_pk, instrument_warnings = _import_instrument(
                request,
                zip_file.read(package_info["zip_path"]),
                package_info,
                raw["experiment"][0]["fields"].get("num_words"),
            )
            warnings += instrument_warnings
        elif "instrument" in raw:
            warnings.append(OLD_INSTRUMENT_WARNING)

        # Step 2: Reconstruct filer media files using an all-or-nothing strategy.
        # Old exports' instrument CSVs ("source": "instrument") are left out.
        experiments_root = Folder.objects.get(name="experiments", parent=None)
        exp_media = {
            pk: meta
            for pk, meta in media_files.items()
            if meta.get("source") != "instrument"
        }
        media_pk_map = _resolve_media(
            exp_media, experiments_root, exp_name, zip_file, request.user
        )

    # Step 3: Ensure the imported experiment gets a unique name.
    candidate_name = exp_name
    if Experiment.objects.filter(exp_name=candidate_name).exists():
        candidate_name = f"{exp_name} copy"
        n = 1
        while Experiment.objects.filter(exp_name=candidate_name).exists():
            candidate_name = f"{exp_name} copy {n}"
            n += 1

    # Step 4: Import the experiment hierarchy with direct FK remapping.
    exp_pk_map: dict = {}
    for exp_obj in _deserialize(raw["experiment"]):
        old_pk = exp_obj.object.pk
        exp_obj.object.id = None
        exp_obj.object.created_on = timezone.now()
        exp_obj.object.user = request.user
        exp_obj.object.exp_name = candidate_name
        _remap_fk(exp_obj.object, "loading_image", media_pk_map)
        exp_obj.object.instrument_id = new_instr_pk
        requested_group_pks = exp_obj.m2m_data.get("sharing_groups", [])
        if requested_group_pks:
            valid_group_pks = set(
                Group.objects.filter(pk__in=requested_group_pks).values_list(
                    "pk", flat=True
                )
            )
            if valid_group_pks != set(requested_group_pks):
                exp_obj.object.sharing_option = Experiment.PUBLIC
                exp_obj.m2m_data["sharing_groups"] = []
        exp_obj.save()
        exp_pk_map[old_pk] = exp_obj.object.pk

    list_pk_map: dict = {}
    for list_item in _deserialize(raw["lists"]):
        old_pk = list_item.object.pk
        list_item.object.id = None
        _remap_fk(list_item.object, "experiment", exp_pk_map)
        list_item.save()
        list_pk_map[old_pk] = list_item.object.pk

    outerblock_pk_map: dict = {}
    for outer in _deserialize(raw["outerblocks"]):
        old_pk = outer.object.pk
        outer.object.id = None
        _remap_fk(outer.object, "listitem", list_pk_map)
        outer.save()
        outerblock_pk_map[old_pk] = outer.object.pk

    block_pk_map: dict = {}
    for inner in _deserialize(raw["innerblocks"]):
        old_pk = inner.object.pk
        inner.object.id = None
        _remap_fk(inner.object, "outerblockitem", outerblock_pk_map)
        inner.save()
        block_pk_map[old_pk] = inner.object.pk

    # Exports from before trial_type carry the old boolean flags.
    for t in raw["trials"]:
        f = t["fields"]
        if "trial_type" not in f:
            f["trial_type"] = (
                TrialItem.ATTENTION_GETTER
                if f.get("is_attention_getter")
                else TrialItem.CALIBRATION
                if f.get("is_calibration")
                else TrialItem.REGULAR
            )
        f.pop("is_attention_getter", None)
        f.pop("is_calibration", None)

    # Attention getters first, so each trial's attention_getter can be remapped
    # to the already-imported copy as it is saved.
    trials = sorted(
        _deserialize(raw["trials"]),
        key=lambda t: not t.object.is_attention_getter,
    )
    trial_pk_map: dict[Any, Any] = {}
    for trial in trials:
        old_pk = trial.object.pk
        trial.object.id = None
        _remap_fk(trial.object, "blockitem", block_pk_map)
        _remap_fk(trial.object, "attention_getter", trial_pk_map)
        for field_name in _TRIAL_FILE_FIELDS:
            _remap_fk(trial.object, field_name, media_pk_map)
        trial.save()
        trial_pk_map[old_pk] = trial.object.pk

    for question in _deserialize(raw["questions"]):
        question.object.id = None
        _remap_fk(question.object, "experiment", exp_pk_map)
        question.save()

    for cq in _deserialize(raw["consentquestions"]):
        cq.object.id = None
        _remap_fk(cq.object, "experiment", exp_pk_map)
        cq.save()

    return warnings
