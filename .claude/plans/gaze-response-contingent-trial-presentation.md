# Gaze/Response-Contingent Trial Presentation

## Context

e-Babylab originally pre-generated the full ordered trial sequence on the server at experiment start and shipped it as JSON to the frontend, which iterated through it. That made it impossible to branch on participant behaviour (gaze, key presses, accumulated performance). The goal is a **per-trial request/response model** where the backend decides the next trial after each result is stored, enabling gaze-contingent, response-contingent and habituation-driven designs.

---

## Suggested PR Sequence

| PR | Stage | Est. scope | Status |
|----|-------|-----------|--------|
| PR 1 | Stage 1: Dynamic trial fetching (`nexttrial` API) | Medium — pure refactor, no new features | Released in `v2.0.0a3` |
| PR 2a | Stage 2: Server-side dwell check + attention getter trial type + Mermaid read-only flowchart | Large | Released in `v2.0.0a4` (#39) |
| PR 2a-fix | Stage 2 follow-up: recover unsent media uploads, wait for uploads on fullscreen exit / global timeout | Medium | Released in `v2.0.0a4` (#41) |
| CDI | CDI instrument packages: `.cdi.zip` built by an R script, server-side calibration per test length in a background worker, theta scores, held-out quality checks (`.claude/plans/cdi.md`) | Large | Released in `v2.0.0a5` (#74) |
| CDI labels | Per-experiment CDI word labels; docs on how estimation differs from the papers (`cdi.md` §3) | Medium | Not started; before `v2.0.0b1` |
| PR 3 | Stage 3: Response-contingent branching (`TrialBranchRule` with detour then carry on/repeat/skip-block, feedback trials, `is_success`, Mermaid chart split into list and block pages) | Medium | In progress (branch `response-branching`) → `v2.0.0a6` |
| PR 2b | Stage 2: Interactive Reactflow admin editor for trial branching | Large — custom admin view + bundled JS | Deferred: after PR 3, ideally after PR 4 |
| PR 4 | Stage 4: Block-level accumulated conditions (`BlockTransitionRule`: end the block early when habituation or success conditions are met; look-away trial ending with a live JS gaze helper) | Large | Not started |
| PR 5 | Stage 5: Gaze-triggered audio selection (looked-at / not-looked-at, chosen in the browser, per-cell audio) | Large | Not started |
| PR 6 | Stage 6: Native text stimuli | Small — new field type, frontend rendering | Not started |
| Maint. | Vitest 3 → 5; e2e waits for unit tests; SHA-pinned actions | Small | Merged: Vitest 5 (#71), e2e gating and SHA pins (#73) |
| Roles | Default role groups (Researcher, Instrument manager; Admin = superuser), roles excluded from sharing, owner-only delete, private import fallback | Small | Not started; before `v2.0.0b1`, so beta researchers get accounts without hand-set permissions |
| PR 7+ | Stage 7: Project-wide type hints + Google-style docstrings (one PR per module) | Medium overall — no behaviour change | Not started |
| Docs | Refresh the Trial admin screenshot (`docs/source/user_guide/experiment-setup.md`, TODO comment) | Small | In `v2.0.0rc1`; retake if PR 5 or 6 changes the trial form |

**Minimum viable set for most common research designs:** PR 1 + PR 2a + PR 3.
PR 2b (interactive flowchart editor) significantly improves usability but is not required for correct behaviour.
PR 5 (gaze-triggered) is needed for looking-while-listening and active learning designs.

---

## Current Architecture (after Stages 1–2)

- `views.experiment_run()` renders the run page with only the first trial, the one after it, and the video list (iOS unlock).
- `src/experiments/static/experiments/js/experiment.js`: after each `POST /run/storeresult`, calls `POST /run/nexttrial`, which returns `{done}` or `{done: false, trial, upcoming}`.
- The next trial is the first trial in the participant's order with no result yet, unless the last trial failed its gaze dwell check, in which case it is that trial's attention getter.
- Dwell is computed server-side from stored `webgazer_data` (`gaze.py`) in `nexttrial` and in the report; other ROI measures are computed only at report time.
- The only branching field is `TrialItem.attention_getter` (+ dwell check fields).

---

## Proposed Phased Plan

---

### Stage 1 — Dynamic Trial Fetching (prerequisite for all other stages)

**Status:** Merged as #31, released in `v2.0.0a3`.

**As built:** `POST /<uuid>/run/nexttrial` returns `{done: true}` or `{done: false, trial, upcoming}` (`upcoming` lets the frontend preload the next stimulus). `/run` bootstraps the first trial, the upcoming one and the video list. `storeresult` still returns only `{resultId}`. No model changes; presentation was identical to before.

---

### Stage 2 — Gaze Dwell Time Check + Attention Getters

**Status:** Merged as #39 (PR 2a) and #41 (unsent-uploads follow-up), both released in `v2.0.0a4` (2026-11-08). The interactive editor (PR 2b) is deferred until after PR 3 (see Branching Rule UI). This section is a reference for later stages; the implementation details are in the PRs.

**Behaviour:** if a regular trial's dwell in its target area is below `min_dwell_time`, its attention getter (AG) is shown once, then the run **continues** with the next trial (no repeat, so no loops). In the UI and docs this is the **gaze dwell time check**: its settings only decide when the AG is shown. Gaze is still recorded and reported as before (EyeTrackingData samples, plus the new "Dwell (ms)" column), whether or not a trial has the check.

**Decisions later stages build on:**
- **Dwell is computed server-side** from the `webgazer_data` that `storeresult` already posts, in `nexttrial` and in the report. Post-trial decisions (Stages 2–4, incl. habituation) stay server-side; only Stage 5's mid-trial need gets a JS ROI helper. No separate per-participant run state (the original plan's `SessionState` model was dropped): anything a decision needs, such as attempt counts or earlier dwell times, is worked out from the stored `TrialResult`s.
- **An AG is a `TrialItem` with `trial_type = AG`**, not a separate model, so it gets every trial capability for free. AGs are left out of the normal order wherever they sit in the list (they use their own block's background colour). Stage 3 detour/feedback trials follow the same pattern.
- **One `trial_type` field** (`REG` Regular, `CAL` Eye-tracking calibration, `AG` Attention getter) replaced the boolean flags; `is_calibration` / `is_attention_getter` remain as read-only properties. New trial kinds extend its choices.

**`TrialItem` fields:** `trial_type`; `attention_getter` (FK to an AG in the same list, `on_delete=RESTRICT`: deleting an AG that is still referenced is refused, but a cascade can delete both); `min_dwell_time` (ms); `dwell_target_type` (`ANY` anywhere on screen / `CELL`) with 1-based `dwell_target_row/col`.

**Validation:** DB constraints: only regular trials have a dwell check; `attention_getter` and `min_dwell_time` are set together; rows/cols ≥ 1. `clean()`: the AG is in the same list; a referenced AG can't change type; a `CELL` target is inside the grid; the check needs `record_gaze` and `min_dwell_time` ≤ `max_duration` (except video trials without user input); none on calibration trials. The inline formset catches "retype A + point B at A" in one save.

**`gaze.py`** (pure functions): `roi_cell` gives a 1-based `(row, col)`, `0` on an axis = off-screen (WebGazer clamps off-screen gaze to the edge, so both edges count as off-screen); the reporter uses it too. `dwell_time` sums `min(Δt, 100 ms)` over consecutive sample pairs whose first sample is in the target, so gaps where the face was lost don't count as looking.

**Runtime rules (`nexttrial`):**
- Looks at the latest non-PAUSE result. If its trial has a dwell check (regular trial, eye-tracking recording, `record_gaze`) and dwell is too low, it returns the AG with the triggering trial's `trial_number`; otherwise the next pending trial. Once the AG's result is stored, the sequence continues. Refetching returns the same answer.
- No samples ⇒ dwell 0 ⇒ AG. No AG after the final trial of the experiment.
- Resuming (reloading `/run`) never starts with an AG: it repeats the most recent completed calibration under the next pending trial's number, then shows that trial.
- Completeness counts distinct completed non-AG trials.
- Pause rows record the trial on screen (incl. AGs) and share its number.

**Report:** AG rows share the triggering trial's number; "Trial Type" column (Trials and EyeTrackingData sheets); "Dwell (ms)" column for every gaze-recorded non-calibration trial, using its configured target (`ANY` by default).

**Also in PR 2a:** `create_trial_dict`'s `trial_type` key (video/image) was renamed to `stimulus_type`; experiment import remaps `attention_getter` to the imported copies; switching a saved experiment from eye-tracking to non-eye-tracking clears dwell checks and resets CAL/AG trials to REG after a browser confirm (cannot be undone). Admin: the trial form groups its fields into sections, and the eye-tracking sections only appear when the experiment records eye-tracking.

**Mermaid flowchart (read-only):** `flowchart.list_flowchart(list_item)` renders in the `ListItem` change view: outer/inner blocks as nested subgraphs, solid arrows for configured order (none when randomised), AGs as a distinct shape with dashed edges labelled with the threshold (and cell). Shows saved state only. Mermaid comes from jsdelivr, version pinned with an SRI hash; if the CDN is unreachable the raw source is shown. PR 3 splits it into a list-page block chart and per-block trial charts (see Stage 3).

**Unsent media uploads (#41).** Recordings upload as 1 s chunks through a sequential queue, with a merge request last; leaving the page dropped the rest, leaving unmerged chunks on disk.
- `webcam.recover_recordings` merges leftover chunks of a result with no `webcam_file` into `…_partial.webm` and attaches it, on resume and at report time (only chunks untouched for 10 min).
- Fullscreen exit and the global timeout (`interruptRun`) abandon the current recording and wait up to 30 s for the queue before the pause/thank-you page. After 10 failed uploads, all waits are released so the participant still reaches the thank-you page.
- Closing the tab, crashes and network drops are covered only by recovery.

**Deferred:**
- Preloading AG videos (they load on fetch); add if the delay is noticeable.
- "Repeat trial after AG" → Stage 3 (Scenario 4: "looking check failed: AG, then repeat").
- Unsent-upload option C: keep the queue in IndexedDB across a pause and finish uploading after resuming (only helps participants who resume in the same browser).

---

### Stage 3 — Response-Contingent Branching (Feedback + Repeat)

**Status:** Design in progress on branch `response-branching`. The flow model below was decided 2026-11-28; the model fields are a sketch until the design doc is approved.

**Goal:** Define success criteria per trial; show feedback; repeat or skip ahead based on the outcome.

**Flow model: forward-only actions, not trial-to-trial jumps (decided 2026-11-28).** The original sketch had `on_success` / `on_failure` FKs to any trial. That clashes with how the next trial is chosen ("first trial in the participant's order with no result yet"): a jump ahead would later come back to the trials it skipped, and a jump back to a finished trial could never be shown. PsychoPy and jsPsych have no "go to trial X" either; their flows only move forward, with *skip if* (PsychoPy Routine settings / jsPsych `conditional_function`), *end loop early* (`loop.finished = True`) and *repeat until correct* (inner loop with large `nReps` / `loop_function`). Stage 3 follows the same model. For success and for failure separately, the researcher picks:
- **Show first:** nothing, or a detour trial shown once off-sequence, like an attention getter (feedback, reminder).
- **Then:** carry on, repeat this trial (up to `max_attempts`), or skip the rest of this block ("train until correct, then test"). "Block" here is the inner block (`BlockItem`) the trial is in. All rules, including Stage 4 block rules, act on inner blocks only (proposed 2026-12-09; the 2025 doc asked for outer blocks, so confirm with researchers, see Stage 4's questions).

The run never rewinds: a skipped trial is never shown later. Example, Training block T1 → T2 → T3 and Test block T4 → T5, T1 rule "on success, skip rest of block": success gives T1 → T4 → T5; failure gives T1 → T2 → T3 → T4 → T5. To skip from mid-block to mid-block, researchers split blocks so the target starts a block (accepted as rare).

The pending-trials model stays: skipped trials get a marker `TrialResult` row with `key_pressed = "SKIPPED"` (like PAUSE rows; shown in "Response Keys"), stored at the moment of the skip so it sorts right after the triggering trial. They aren't pending and count as done for completeness; everything that ignores PAUSE rows (latest result in `nexttrial`, attempt counts, dwell, Stage 4 tallies) ignores them too.

**Model sketch: `TrialBranchRule`** (OneToOne to `TrialItem`; fields depend on the researcher answers below):
```python
class TrialBranchRule(models.Model):
    trial = OneToOneField(TrialItem)
    # Success checks (Scenarios 1 and 4): a response check, a looking check, or both.
    # At most one of each kind: a trial ends at its first response key, so two response checks
    # can't both pass ("either key" is a key list), and "cell A or B" is one target with two cells.
    use_response = BooleanField(default=False)
    response_keys = CharField(null=True)        # comma-separated subset of the trial's response_keys, may include
                                                #   "click"; passes if the key that ended the trial is in it
    response_cells = JSONField(null=True)       # where a click must land, [[row, col], ...]; null = anywhere
    response_failure_detour = ForeignKey(TrialItem, null=True)  # "If Response fails"
    on_response_failure = CharField(choices=[('CONTINUE', ...), ('REPEAT', ...), ('SKIP_BLOCK', ...)], default='CONTINUE')
    use_gaze = BooleanField(default=False)
    gaze_cells = JSONField(null=True)           # where gaze counts (roi_cell); null = anywhere on screen
    gaze_min_dwell = PositiveIntegerField(null=True)  # ms, summed over gaze_cells
    gaze_failure_detour = ForeignKey(TrialItem, null=True)      # "If Looking fails"
    on_gaze_failure = CharField(choices=[('CONTINUE', ...), ('REPEAT', ...), ('SKIP_BLOCK', ...)], default='CONTINUE')
    # Only with both checks:
    combine = CharField(choices=[('AND', ...), ('OR', ...)], default='AND')
    #   AND: a check's failure path applies when only it fails; both_fail_uses picks one when both fail.
    #   OR: fails only if both fail, using both_fail_uses' failure path (the form shows one "If both fail" row).
    both_fail_uses = CharField(choices=[('GAZE', ...), ('RESPONSE', ...)], default='GAZE')
    # With one check, its failure fields are the form's "If it fails" row, so adding the
    # other check later keeps them.
    success_detour = ForeignKey(TrialItem, null=True)  # off-sequence, like an AG
    on_success = CharField(choices=[('CONTINUE', ...), ('REPEAT', ...), ('SKIP_BLOCK', ...)], default='CONTINUE')
    max_attempts = PositiveSmallIntegerField(null=True)  # once used up, the trial stays failed, its failure detour is skipped, and the run carries on
```
If Scenario 7 (a different path per response) is needed, this becomes an ordered list of cases (condition → detour → action) with an "otherwise" case, and `is_success` becomes an outcome label. Audio-only feedback fields are added only if Scenario 2 asks for them.

**New `TrialResult` field:** `is_success = BooleanField(null=True)`, set by the backend when evaluating the rule, stored permanently.

**Snapshot the trial settings on each result.** The report describes every row with the trial's *current* settings, so editing an experiment mid-study rewrites past participants' rows. Today (Stage 2): removing a dwell check makes "passed the check" and "no check" look the same; changing the dwell target recomputes "Dwell (ms)" for everyone; retyping an unreferenced AG to REG shows old AG rows as "Regular" and, since they now share their trigger's trial number, switches those participants to ordinal numbering (`Reporter._get_trial_results`). Stage 3 makes this worse: changing a success rule would change what earlier successes meant. **Decided (2026-12-09): each result aligns with the trial as the participant ran it.** When a result is stored, `storeresult` also stores a snapshot of every trial setting the report shows (type, stimuli and onsets, max duration, user input and keys, grid size, recording options, dwell check and target, AG link, branch rule) on the `TrialResult` (e.g. one `trial_settings` JSONField), and the report reads every trial column from it instead of the live `TrialItem`. Numbering and dwell use the snapshot too, so later edits change nothing for earlier participants. Rows stored before this fall back to the live trial.

**Report columns for analysis-relevant settings (decided 2026-12-09).** Every setting that changes what a row means for analysis gets its own Trials-sheet column, read from the snapshot, so mid-study edits are visible per row: "Dwell Target" (`any` or `(row,col)`, the area "Dwell (ms)" was measured in) and "Dwell Threshold (ms)" (blank when the trial had no check); the success checks as text ("Response Check", e.g. `left/click (1,1)/(1,2)`; "Looking Check", e.g. `any ≥ 1000 ms`; "Combine" AND/OR), the outcome ("Success", plus "Failed Check" (looking/response/both) so it shows which failure path ran; or "Outcome" if Scenario 7 is needed), "Attempt" and "Max Attempts" (so a failed final attempt can be told apart from one with retries left, also when the limit changed mid-study). A trial that required input and reached its maximum duration with no response shows "timeout" in "Response Keys" (the only way such a trial is stored without a response: interrupted trials aren't stored and pauses have PAUSE rows; today it is blank, the same as trials that never asked for a response), so a no-response failure is told apart from a wrong response while "Success" stays true/false. Settings that only steer the run (detour trial, action) stay out: their effect already shows as AG/feedback rows, repeats and skipped rows.

**Backend — `nexttrial`:** After the result is stored, evaluate the rule → set `is_success`. If the outcome has a detour, return it once (as `_attention_getter_dict` does today); once the detour's result is stored, apply the action: CONTINUE falls through to the pending sequence; REPEAT returns the same trial (until `max_attempts`); SKIP_BLOCK marks the block's remaining trials skipped.

**Repeat semantics (deferred from Stage 2):** Build once here, also covering "repeat trial after attention getter". Under Scenario 4's proposal the AG is a kind of feedback, so this is just the looking check's "on failure: AG, then repeat", with no field of its own. Repeat = re-run from start (post-trial check; mid-trial resume would need live JS gaze). Needs:
- Attempt count = number of non-PAUSE `TrialResult`s for that trial item.
- **Webcam filename attempt suffix** — `…_trial{n}_{label}_…` is identical on repeat and would overwrite the earlier recording (cf. #38).
- Report "Attempt" column; ordinal-numbering fallback ignores repeats.

**Repeat later (only if Scenario 3a needs it):** "later" = the end of the trial's inner block. Once the block has no pending trials, show its trials whose latest attempt failed with "repeat later" and still have attempts left, oldest failure first; all derived from stored results, so resume still works. A queued trial that fails again re-queues until `max_attempts`. Randomness needs no stored state: seed it like `_trial_sequence`'s shuffles (participant UUID, plus block and round), so a reload gives the same order. Random order at the end of the block is cheap; a random position among the remaining trials is possible the same way (seed per trial and attempt) but needs more logic, since positions shift as other trials fail and queue (Scenario 6b). Interactions: "skip the rest of the block" and a Stage 4 block rule drop the queue too; "trials remain" (e.g. for the no-AG-after-the-last-trial rule) counts queued repeats; repeats share their trial's number, told apart by "Attempt".

**Open for the design doc:** the researcher questions below. Technical, not for researchers: moving Stage 2 dwell checks (`attention_getter`, `min_dwell_time`, dwell target) into rules: fields dropped from `TrialItem`, migration from `v2.0.0a4` data (or left to the rc1 reset), report and flowchart read the rule; Stage 2 runtime rules carry over to all detours (resume never starts with a detour; whether feedback, unlike an AG, still shows after the experiment's last trial); a "Feedback" trial type vs reusing AG (Scenario 2 proposal).

**Admin UI:** Trials are already edited as inlines on the block page, and Django admin can't nest inlines (Grappelli neither; `django-nested-admin` would be a new dependency of uncertain Grappelli compatibility). So `TrialItemInline`'s form gets extra fields for the rule, saved to the `TrialBranchRule` row, shown as their own section and hidden by the admin toggle when not relevant, like the dwell-check section. The rule stays in its own table, so `TrialItem` doesn't grow. The response check's keys are a dropdown of checkboxes of the trial's response keys, rebuilt by the admin script as "Response key(s)" is edited, since that field may be unsaved; stored comma-separated. Target cells are a checkbox grid matching the trial's grid. Sketch (each part appears only when it applies):
```
── Success rule ───────────────────────────────────────────────────────────
[x] Response    Keys [ ☑ left  ☑ click ▾ ]   Click target ( ) anywhere (•) cells [grid]   ← only for "click"
[x] Looking     Target (•) anywhere ( ) cells [grid]   at least [ 1000 ] ms                (eye-tracking only)

Success needs      (•) both (AND)   ( ) either one (OR)                                    ← only with both checks
If Looking fails   Show first [ AG-video ▾ ]     Then [ Repeat this trial ▾ ]              ← AND only
If Response fails  Show first [ oops ▾ ]         Then [ Carry on ▾ ]                       ← AND only
If both fail, use  (•) the Looking row   ( ) the Response row                              ← AND only
If both pass       Show first [ — nothing — ▾ ]  Then [ Carry on ▾ ]
Max attempts       [ 3 ]                                                                    ← only with a "Repeat"
```
With OR, the failure rows become one "If both fail" row (and "If either passes"). With one check, there is no "Success needs" and the rows read "If it fails" / "If it passes". With no check ticked, the trial has no rule. The flowchart shows one dashed failure branch per failure row. Validation: a key or click success criterion needs `user_input = YES` and the key (or "click") in `response_keys`; a target cell must be inside the trial's grid.

**No cycles (applies to the success rule and to Scenario 7's cases):** (1) actions only move forward (carry on / repeat / skip rest of block), so no path leads back to an earlier trial; (2) any "repeat" requires `max_attempts`, counted per trial across all outcomes or cases, which also bounds "repeat later" queues; once used up, the run carries on without the failure detour (Scenario 3b); (3) detour trials (AG, Feedback) can't have rules of their own, so feedback can't lead to more feedback (extends Stage 2's "only regular trials have an attention getter"). Enforced by DB constraints and `clean()`, like the Stage 2 rules.

**Flowchart: split by page level (decided 2026-12-09).** One list-wide chart of every trial grows too long once rules add edges, so PR 3 splits it:
- **List page** (`list_flowchart`): outer blocks → inner blocks only, no trials. Order edges, Stage 4 block rules, and a badge per inner block (e.g. "3 trials with rules · 2 AGs"); a plain list of links to each inner block's page under the chart (Mermaid `click` links would need `securityLevel: 'loose'`).
- **Inner block page** (new `block_flowchart(block)`, on `BlockItemAdmin`, where trials and their rules are edited): that block's trials, order edges, repeat as a self-loop, detours as dashed edges, skip-block as an edge to a "next block" node. A detour trial in another block shows as an outside node labelled with its location ("AG-video — Outer 1 › Feedback").
- Both charts sit in a container capped with `max-height` + `overflow: auto`, as a fallback for long blocks (the Grappelli show/hide group stays).

**Verification:** Parametrised pytest tests for all combinations of key/gaze/both success criteria and actions; `block_flowchart` output for rule edges and outside detour nodes; `list_flowchart` output for blocks and badges.

---

### Stage 4 — Block-Level Accumulated Conditions (Habituation + Consecutive Successes)

**Goal:** End a block early based on accumulated gaze or success metrics across its trials (habituation, learning criteria).

**New model: `BlockTransitionRule`** (linked to the inner block, `BlockItem`, like Stage 3's skip):
```python
class BlockTransitionRule(models.Model):
    block = OneToOneField(BlockItem)
    condition_type = CharField(choices=[
        ('DWELL_HABITUATION', ...),   # dwell drops to X% of first-N-trial average
        ('SUCCESS_RATE', ...),        # success rate >= threshold
        ('SUCCESS_COUNT', ...),       # consecutive successes >= threshold
    ])
    window_size = IntegerField(null=True)   # N trials to compute reference dwell
    threshold = FloatField()                # percentage (0–1) or count
    on_met = CharField(choices=[('END_BLOCK', ...), ('END_EXPERIMENT', ...)], default='END_BLOCK')
```
**(revised to match Stage 3's forward-only model)** The earlier `next_outer_block` jump target is dropped: like trial-level jumps it clashes with pending-trial sequencing. Meeting the condition ends this block early (PsychoPy `loop.finished`), or the experiment. **(proposed 2026-12-09, to confirm: inner blocks only; the 2025 doc asked for outer blocks)** Rules attach to `BlockItem`, the same level as Stage 3's "skip the rest of this block", so there is one block level to explain; a phase the rule counts across must be one block (no windows spanning blocks).

**Accumulators:** compute from stored `TrialResult`s (dwell from `webgazer_data`, `is_success` from Stage 3), as Stages 2–3 do, instead of a `SubjectData.session_state` JSON blob. Add the blob only if recomputing proves too slow.

**Backend — `nexttrial`:** After each regular trial in the block (once its detour, if any, has been shown), evaluate the block's `BlockTransitionRule`. If met → mark the block's remaining trials skipped (Stage 3 marker).

**Interaction with Stage 3 trial rules (proposed 2026-12-09; confirm with researchers, see Stage 4's questions):**
1. **Scope:** trial rules and block rules both act on the trial's inner block; either can skip its remaining trials.
2. **Block rule wins:** if a trial's rule says repeat but the block condition is met after it, the block ends and the repeat is dropped. A detour already due is still shown first.
3. **Tallies use the final attempt** of each trial (dwell average, "first N trials", success rate); earlier attempts don't count. With "repeat later", a queued trial's latest attempt so far counts until its repeat replaces it.
4. **Consecutive successes:** a failed attempt breaks the streak, and a successful repeat starts a new one at 1. Open: whether trials without a success rule are left out (neither count nor break the streak, not in the success-rate denominator) or count as failures. Proposal: left out, so filler trials don't reset streaks.
5. **Checked after every trial shown**, since any trial can turn out to be the last one shown (a trial rule may skip the rest). Rate and habituation conditions only fire once `window_size` trials have been shown, so one early success can't end the block.
6. **Only regular trials count or trigger a check.** AG, feedback and skipped rows are never in a tally, and an AG placed in another block never triggers that block's rule (stated so the implementation filters them, not because counting them was proposed).

**Look-away trial ending (infant-controlled trials; wanted, decided 2026-12-09).** A third way for a trial to end, besides a response and `max_duration`: once the participant has looked away for X ms. Built with Stage 4 because habituation uses it (each trial's looking time is the habituation measure); it changes no branching.
- `TrialItem` (or a small related model): `end_on_look_away_ms` (null = off) and where counts as looking (anywhere on screen / target cells, as in the looking check). Needs eye-tracking (`record_gaze`, experiment recording option); not on calibration trials.
- Browser: a JS port of `roi_cell` (the helper Stage 5 also needs, so it is built here first) follows WebGazer's predictions during the trial; a look-away timer ends the trial like `max_duration` does. Vitest pins its cell logic to the Python `roi_cell` cases.
- Reported as "look-away" in "Response Keys" (like "timeout"); looking time stays in "Dwell (ms)".
- Open (researcher questions below): minimum look before a look-away can end the trial; whether lost face tracking counts as looking away; screen vs target area.

**Admin UI:** rule fields on the inner block's form, next to its other settings (randomise trials, background colour), as a section like the trial rule. That form appears on the outer block page (`BlockItemInline`) and on the inner block's own page (`BlockItemAdmin`), so researchers set it where they already set up blocks; no nested inline. The rule still ends only that inner block.

**Flowchart:** On the list-page chart, an "ends early if …" edge from each block with a rule to the next block.

**Verification:** pytest tests simulating habituation (decreasing dwell) and success-count conditions.

**Questions for researchers (ask once Stage 3 is done; none of them change Stage 3):**
- **Look-away trial ending:** A trial can end once the participant has looked away for X ms. (1) Must they first look for a minimum time (e.g. 500 ms) before a look-away can end the trial? *Proposal: yes, a researcher-set minimum, so a trial can't end at onset.* (2) When face tracking is lost (no gaze predictions), does that count as looking away? *Proposal: yes, after the same X ms; it usually means the child turned away.* (3) Looking away from the screen, or from the target area?
- **Block level:** The doc says block conditions must work on outer blocks ("go to block X once the condition is met on block Y"). The current proposal puts them on inner blocks, like Stage 3's skip, and only moves forward: meeting the condition ends the block and the run carries on with the next one. Is a habituation or training phase an inner block or a whole outer block in your designs, and is "block X" always the next block?
- **Counting across blocks:** The doc's windows can span blocks, and success rates can look back over all trials so far. The proposal counts within one block only. Do designs need counts across blocks?
- **If the condition is never met:** The doc asks about a maximum number of trials. Is a habituation block a fixed set of trials (the block simply ends when they run out), or the same stimuli repeated until the condition is met, up to a maximum?
- **Other conditions from the doc:** Failure streaks (e.g. 5 incorrect in a row) use the same counter as success streaks ("N successes / failures in a row"), and looking *percentage* over the last n trials is the habituation measure computed as a percentage. Are they needed?
- **Habituation window reference:** Is the reference dwell always "first N trials" or can the researcher pick any N consecutive trials not including the current one? Rules count within one block only: is a habituation or training phase always a single block (not split into several shuffled blocks)?
- **Trial and block rules together:** If a trial is due to repeat but the block's condition has just been met, the block ends and the repeat is dropped. Agreed?
- **Repeated trials in tallies:** Only a trial's final attempt counts towards the block's looking-time average, "first N trials" and success rate. Agreed?
- **Consecutive successes:** A failed attempt breaks the streak and a successful repeat starts a new one at 1. Agreed? Trials without a success rule (e.g. fillers): leave them out of streaks and success rates, or count them as failures? *Proposal: leave them out.*
- **When the condition is checked:** After every trial shown, but rate and habituation conditions only once at least N trials have been shown. Agreed?
- **When the condition is met:** End the block and carry on with the next one, or end the experiment? (Jumping to a specific later block is asked in Scenario 5a, since it would change Stage 3.)

---

### Stage 5 — Gaze-Triggered Stimulus Selection (Looking-While-Listening / Active Learning)

**Goal:** At trial onset, measure where participant is looking → use that to select which audio/stimulus to play (Cases 2 and 3 from the requirements). Needed soon — include in near-term plan.

**Sub-cases** (both choose the audio from where the participant looked during a window just before audio onset; the picture is the trial's existing `visual_file`, already on screen):
- **Case 2 (looking-while-listening):** play the audio for the picture **not** looked at. RT = latency from audio onset until gaze reaches that target.
- **Case 3 (active learning):** play the audio for the picture looked at **most**. Optionally, pair that choice with test trials in a later block.

Both use one measure, "the cell looked at most in the last `gaze_window_ms` before `audio_onset`" (a short window ≈ "where they look at onset"), and differ only in a mode.

**Model: `GazeAudioSelection`** (OneToOne to `TrialItem`, edited like Stage 3's rule: extra fields on the trial form, own section, own table, so `TrialItem` doesn't grow):
```python
class GazeAudioSelection(models.Model):
    trial = OneToOneField(TrialItem)
    mode = CharField(choices=[('LOOKED_AT', ...), ('NOT_LOOKED_AT', ...)])
    gaze_window_ms = PositiveIntegerField()   # window ending at the trial's audio_onset

class GazeAudioOption(models.Model):         # one row per grid cell that has audio
    selection = ForeignKey(GazeAudioSelection)
    row = PositiveSmallIntegerField()        # 1-based, within the trial's grid
    col = PositiveSmallIntegerField()
    audio_file = FilerFileField()            # real file field: picker, delete protection, import remap
```
How the per-cell audio files are entered in the trial form (fixed fields for a 1×2 / 2×1 grid vs repeated rows) is for the design doc; the nested-inline limit applies here too.

**Fits the existing trial fields:** `visual_file` stays the picture; `audio_onset` is the moment of choice; `grid_row/grid_col` define the cells; `audio_file` becomes the **fallback** played when there is no clear look (off-screen, no gaze, tie). `NOT_LOOKED_AT` needs exactly two options (otherwise "the other one" is ambiguous). Needs eye-tracking (`record_gaze`, experiment recording option), like the dwell check.

**Selection runs in the browser** (no `selectstimulus` endpoint): the trial dict carries the options, all audio is preloaded, the JS ROI helper (built in Stage 4 for look-away ending) finds the most-looked-at cell when `audio_onset` is reached, and the chosen audio plays with no server round trip (a delay there would spoil onset timing). The result posts the chosen cell and the audio's actual start time (client clock, same as the gaze samples' `t`), stored on `TrialResult` and in the result's settings snapshot.

**Report:** "Chosen Cell (row,col)", "Audio Played", "Fallback Used", and for `NOT_LOOKED_AT` a "Look Latency (ms)" column (audio start → first sample in the target cell), computed from `webgazer_data` like dwell.

**Retention pairing (Case 3 extension):** later trials read the chosen cell back from those `TrialResult`s (no session-state blob, as in Stage 4) to show the objects the participant chose. Design when Stage 5 starts.

---

### Stage 6 — Native Text Stimuli

**Goal:** Display text as a visual stimulus without requiring researchers to pre-render images.

**Changes:**
- New `TrialItem` field: `visual_type = CharField(choices=['IMAGE', 'VIDEO', 'TEXT', 'NONE'], default='IMAGE')` (`NONE` = background colour only, e.g. audio-only feedback trials; until then researchers upload a blank image), `visual_text = CharField(null=True)`, `visual_text_style = JSONField(null=True)` (font size, colour, position)
- Frontend: `showNextTrial()` checks `stimulus_type === 'text'` (renamed from `trial_type` in PR 2a) → renders a styled `<div>` instead of `<img>`/`<video>`
- `create_trial_dict()` (or new `nexttrial` endpoint) includes `visual_text` and `visual_text_style`

**Question for researchers (after Stage 3):** Is text stimuli blocking any active experiment designs, or can it wait?

---

### Stage 7 — Project-Wide Type Hints + Google-Style Docstrings

**Goal:** Bring existing Python code up to the standard set for new modules in Stage 2 (`gaze.py`, `flowchart.py`): precise type hints (no bare `dict`/`list`/`Any`) and Google-style docstrings (`Args:`, `Returns:`, `Raises:`). Independent of Stages 3–6; can run any time.

**Approach:**
- One PR per module (or small group) to keep diffs reviewable: `cdi.py`, `reporter.py`, `views.py`, `models.py`, `admin.py`, `forms.py`, `import_export.py`, `webcam.py`, `captcha.py`, etc.
- Enforce via ruff once coverage is complete: `[tool.ruff.lint.pydocstyle] convention = "google"`, add `ANN` rules (with per-file ignores during rollout).
- Optional: static type checking (`mypy` + `django-stubs`, or `pyright`) in CI after hints land.

**No behaviour changes.** Verification: existing test suites pass; ruff clean.

---

### Maintenance — Tooling and CI

Small PRs, independent of the stages; each can ride along with the next release.

Done: Vitest 3 → 5 (#71); GitHub Actions pinned to commit SHAs, and e2e runs only after unit tests pass (#73). None open.

---

## Branching Rule UI — Flowchart Required from Day One

Researchers confirmed they need a visual flowchart from Stage 2 onward; FK dropdowns alone are not sufficient to reason about branching structures.

**Approach: Custom Django admin view with an interactive flowchart.**

- A new URL under the admin (e.g. `/admin/experiments/listitems/<id>/flowchart/`) renders a flowchart of all trials and their branching connections within a list.
- **Library:** [Reactflow](https://reactflow.dev/) (MIT licence) bundled as a small ES module — the project already uses ES modules. Nodes = `TrialItem`s; edges = branch rule actions (repeat, detour, skip-block) and `attention_getter` links; block rules = "ends early" edges between `BlockItem` nodes.
- **Editing:** Clicking a node opens the trial's existing Django admin change form in a sidebar/modal. Dragging an edge from a trial to a detour or attention getter trial creates or updates the link; repeat and skip-block are set on the edge's rule. The data stays in the existing models; the flowchart is a visual layer on top.
- **Read-only fallback:** Mermaid (rendered from model data, no editing) inside the `ListItem` change view until the interactive version ships.

**Milestone sequence for UI:**
1. Done in PR 2a: read-only Mermaid flowchart in the `ListItem` admin change view.
2. PR 3 splits the Mermaid chart by page (list page: blocks; inner block page: trials and their rule edges) and caps its height; PR 4 adds block-rule edges to the list-page chart.
3. PR 2b: Interactive Reactflow editor as a dedicated admin view. Drag edges to create/update branch rules; click nodes to edit trial properties.

**Why PR 2b waits (decided 2026-11-28):** PR 2b is a usability layer, not groundwork; PRs 3–5 don't depend on it. The dependency runs the other way: its main edit action creates `TrialBranchRule`s, which PR 3 introduces, so built now it could only edit `attention_getter` links. Build it once PR 3 (ideally PR 4) has settled the edge types, so it isn't reworked per rule model. Pull it forward only if beta researchers find form-based branching setup in PR 3 too hard.

---

## Build Pipeline

The interactive Reactflow admin editor (PR 2b) uses a **scoped Vite build** in its own source directory (not `src/static/`, which is gitignored `collectstatic` output) with its own `package.json` and `vite.config.js`. Output is a single `admin-flow.bundle.js` written into `src/experiments/static/experiments/js/` (gitignored), built into the Docker image at build time via a multi-stage Dockerfile (Node alpine stage → Python stage). End users deploying via Docker never interact with Node. Developers can build via `docker compose run --rm node-builder` without needing Node locally. The existing `experiment.js` ES module files are untouched.

## Resolved Design Decisions

1. **AOI target (Stage 2):** Flexible per trial: `dwell_target_type` (ANY / CELL) with `dwell_target_row/col`.
2. **Dwell computation (Stage 2):** Server-side from stored `webgazer_data`, not live JS. AG flow is "AG then continue" (no repeat). No AG after the final trial of the experiment.
3. **Trial kinds (Stage 2):** One `trial_type` field (REG / CAL / AG), not per-kind booleans. Later stages that add trial kinds extend its choices.
4. **Migrations before v2.0.0:** No production data, so unreleased migrations can be edited in place and need no data step.
5. **Branching flow (Stage 3, revised 2026-11-28):** Forward-only actions (detour, then carry on / repeat / skip rest of block), not trial-to-trial jumps, following PsychoPy/jsPsych. Stage 4 block transitions follow the same model. "Repeat later" (old `repeat_mode = ENQUEUE`) is reopened as Scenario 3.
6. **Stage 5 priority:** Needed soon; in the near-term plan alongside Stage 4.
7. **Branching UI:** Visual flowchart required from day one. Mermaid read-only diagram shipped with PR 2a; PR 3 splits it into a list-page block chart and per-block trial charts, and PR 4 adds block-rule edges; the interactive Reactflow editor (PR 2b) follows PR 3, after the MVP.

## Remaining Open Questions (resolve before each stage)

### Questions for researchers — Stage 3 (response-contingent branching)

To discuss with researchers before the Stage 3 design doc is written. The scenarios build from the simplest design to the most complex; each adds one thing to the one before and gives the current proposal, so researchers react to something concrete. Later scenarios assume the earlier answers.

**Current proposal in one line:** every trial can have a success rule. For success and for failure separately, the researcher picks what to **show first** (nothing, or a detour trial such as feedback or a reminder) and what happens **then** (carry on / repeat this trial / skip the rest of this block). Every outcome defaults to "nothing, then carry on", so researchers only set the outcomes that should differ. The run never jumps to an arbitrary trial.

All examples use one list: a Training block T1 → T2 → T3, then a Test block T4 → T5, each trial requiring a key press. Today trials run T1 → T2 → T3 → T4 → T5, and the only change is the attention getter: a trial shown once before moving on (a *detour*) when the participant didn't look long enough. The next step makes detours available for any outcome (e.g. feedback: T1 → "well done" → T2) and adds two more ways to change the order: repeat the same trial (T1 → T1), or skip the rest of the current block.

**Scenario 1 — A trial has a right answer, but the run carries on regardless.**
T1 counts as a success if the participant presses "left"; whatever happens, T2 comes next. This only defines success and records it.
- **1a. What counts as success.** A response key, a click (anywhere, or in a target cell of the trial's grid), looking at a target cell or anywhere on screen long enough, or a response and looking together? Several keys can count as success (e.g. "left or up", or "left or a click"), and a target can be several cells (a click in A or B; looking at A or B, with looking time summed over them). *Proposal: a response criterion takes a list of keys (and "click"), the key that ended the trial decides; targets are a set of cells or anywhere; at most one response and one gaze criterion per trial, combined with AND (both must pass) or OR (either is enough), chosen by the researcher; see Scenario 4 for what happens when they fail.* Does any design need something this can't express (e.g. "at least X ms in one of the cells" rather than summed)?
- **1b. No response.** A success key or click only works on trials set to "Require user input" (otherwise responses aren't recorded). On those, if T1 times out with no key press or click, is that a failure (same as a wrong key), or a separate outcome with its own settings (which, like every outcome, would by default just carry on to the next trial)? *Proposal: a failure, since the trial required a response. The results mark it as "timeout", not just a failure.*
- **1c. Gaze success.** How should looking at the target (one or more grid cells, or anywhere on screen, as for the dwell check) be measured? Options: total time (ms), percentage of on-screen looking (%), or longest single look (ms); A single look is less reliable with WebGazer: jitter across cell edges breaks a look into pieces. *Proposal: all 3 options, total time as default?*

**Scenario 2 — Feedback, then carry on.**
T1 success → "well done" trial → T2; T1 failure → "try again" trial → T2.
- **2a. Feedback as a trial.** *Proposal: feedback is always a trial (image or video with sound), set up like any other trial, so there is one way to set it up. One feedback trial can serve any number of trials, like an attention getter: set it up once, and reuse everywhere; or give each trial its own. It gets its own trial type, "Feedback", which works like an attention getter without requiring eye-tracking (left out of the normal order, shown only when a rule sends the participant there, numbered after the trial that triggered it).* Is a feedback trial enough, or does feedback need to play over the trial's last frame?

**Scenario 3 — Repeat on failure.**
T1 failure → (optional "try again" trial) → T1 again, up to a maximum number of attempts set by the researcher; success → T2.
- **3a. Repeat now or later.** Should a failed trial be repeated immediately, or later: at the end of its own block (T1 comes back after T2 and T3, before the Test block), or at the end of the whole experiment? *Proposal: immediately; is "end of its own block" or "end of the experiment" needed?*
- **3b. Running out of attempts.** What happens when a trial fails on its last allowed attempt? *Proposal: skip the failure's feedback (e.g. "try again" feedback trial), and "carry on" to the next trial.*

**Scenario 4 — The attention getter as feedback?**
Currently, if the participant looks at T1 for less than X ms, an attention getter (AG) plays and the run carries on to T2. With success rules, the same check could be written as a gaze rule ("looked anywhere on screen for at least X ms") with the AG as its failure feedback.
- **4a. Looking and responding on one trial.** Does a trial ever need both a looking check (with an AG) and a response check? If not, every rule has one condition, and the AG is simply the failure feedback of a gaze rule ("on failure: AG, then repeat"): one mechanism, existing dwell checks become gaze rules, and the AG might merge with the "Feedback" trial type.
- **4b. If a trial needs both.** Say T1's criteria are "looked at the screen for at least X ms" and "pressed *left*". *Proposal (from 1a's two criteria):*
  - *AND (both must pass): each check has its own failure path, used when only that check fails: not looking long enough → AG (then carry on or repeat); wrong response → "oops". When both fail, the researcher picks which path applies (default: looking's, since a response given while not looking says little); the response is still recorded and reported either way. Each attempt shows at most one feedback: three outcomes, a limited form of Scenario 7's cases.*
  - *OR (either is enough): the trial fails only when both fail, so there is one failure path and no order question.*

  *The AG stays a kind of feedback either way.*

**Scenario 5 — Skip ahead on success ("train until correct, then test").**
T1 success → skip T2 and T3 → T4 → T5; T1 failure → T2 → T3 → T4 → T5. Skipped trials are never shown later.
- **5a. What "skip the rest of this block" means.** It ends the block the trial is in (not the outer block around it) and carries on at the start of the next block. Caveat: can't skip to the middle of a block, so to go from T1 success → T5, split the Test block into T4 | T5. Do any of your current or planned designs need to go anywhere else after a trial, i.e. not the next trial, the same trial again, or the start of the next block? *Proposal: no jumps; put the trial you want next in the order, or start a new block with it.*

**Scenario 6 — Randomised blocks per participant.**
- **6a. Skipping the rest of the block.**
For participant who gets T2 → T1 → T3, "Skip the rest of this block" after T1 skips only T3. For participant who gets T1 → T2 → T3, "Skip the rest of this block" after T1 skips T2 and T3. So the skipped trials are different.
- **6b. Repeat later in a shuffled block.** If 3a needs "later", where should repeats go: at the end of their own block in the order trials failed, at the end of their block in random order, or at a random later position among the remaining trials? *Proposal: at the end of their block in random order (like the block's own shuffle, fixed per participant so a reload gives the same order).*

**Scenario 7 — Conditional paths per response (no right or wrong).**
The success rule (Scenarios 1–4) already provides up to three outcomes: looking failed, response failed, success. What it can't do is treat different responses differently, e.g. a choice task where key "left" → "left" feedback, then carry on; key "right" → "right" feedback, then repeat; no response (timeout) → attention getter, then repeat; anything else → carry on. This needs a list of cases, checked in order, first match wins, with a catch-all ("otherwise") at the end. Each response just leads somewhere. Each case still has a "counts as success" checkbox (for keeping track of success rates and streaks across the block).
- **7a. Do any designs need a different path per response?** *Proposal: if any does, build cases from the start, replacing the success rule (its checks become cases), since changing after 2.0.0 means migrating existing experiments. The cost is a longer trial form (a variable list, so probably its own page because of the nesting limit).*


---

## Testing Requirements (all PRs)

- **Existing tests must continue to pass** after every PR: `uv run pytest` (Python) and `npm test` (Vitest unit + Playwright e2e).
- **Update or delete tests** that break due to intentional behaviour changes (e.g. the trials-data JSON in the template changing shape in PR 1).
- **New backend logic gets pytest coverage**: parametrise over edge cases (no trials remaining, mid-session resume, error paths).
- **New JS logic gets Vitest unit tests** where the function is pure or easily isolated (e.g. the JS ROI helper for look-away ending and Stage 5; Stage 2's dwell calculation ended up server-side).
- **New user-facing flows get Playwright e2e tests**: at minimum a happy-path test per PR that runs a minimal experiment through to the thank-you page.
- **Test-driven where practical**: write the pytest/Vitest test first for new backend endpoints and pure JS helpers, then implement.

---

## Release Plan

**Decisions (2026-11-01):** 2.0.0 is the MVP (Stages 1–3); PR 4, 2b, 5 and 6 ship as 2.x minor releases (2b moved after 4 on 2026-11-28). One alpha per merged stage PR. Alphas are tag-only (decided 2026-11-08); GitHub Releases start at `v2.0.0b1` (pre-release for b/rc). Clean migration history at 2.0.0.

**Versioning:** PEP 440 (`2.0.0a4`, `2.0.0b1`, `2.0.0rc1`), git tag `v<version>`. Pushing a `v*` tag publishes the Docker image `ghcr.io/lochhh/e-babylab:<version>` (`publish.yaml`; `{{major}}.{{minor}}` is skipped for pre-releases) and deploys the docs to gh-pages (`docs.yaml`), so the public docs always describe the latest tag, alphas included.

**Roadmap → releases**

| Release | Contents | Gate |
|---|---|---|
| `v2.0.0a3` | PR 1 (#31) dynamic trial fetching, plus #35, #36, #38 | Done 2026-09-27 |
| `v2.0.0a4` | PR 2a (#39): attention getters, gaze dwell time check, trial type, Mermaid flowchart; PR 2a-fix (#41): recovery of unsent media uploads | Done 2026-11-08 |
| `v2.0.0a5` | CDI instrument packages and server-side calibration (#74). Upgrading: old 14-file instruments are deleted on `migrate` (rebuild them with the R script); deployments need the new `worker` service; databases that ran the branch's unsquashed migrations need `migrate experiments 0023 --fake` then `migrate --prune experiments` | Done 2026-12-05 |
| `v2.0.0a6` | PR 3: response-contingent branching, feedback trials, repeat (incl. repeat after AG) | PR 3 merged; MVP feature-complete |
| `v2.0.0b1` | Freeze: no new features or model changes, only fixes and docs | Researchers trial a real MVP design on the test server |
| `v2.0.0rc1` | Migration reset, docs refresh (incl. Trial screenshot), release notes | Beta feedback resolved |
| `v2.0.0` | Stable MVP | rc unchanged after a test-server soak; fresh install + experiment import/export checked |
| `v2.1.0` | PR 4: block-level conditions (habituation) | Merged |
| `v2.2.0` | PR 2b: interactive Reactflow editor | Merged |
| `v2.3.0` | PR 5: gaze-triggered stimulus selection | Merged |
| `v2.4.0` | PR 6: native text stimuli | Merged |
| `2.x.y` | Stage 7 type-hint PRs and bug fixes | Patch releases, or ride along with the next minor |

The order of 2.1–2.4 follows the roadmap (PR 2b after PR 4, since its editor needs the branch and block-transition edge types settled) and can change by priority (Stage 5 is "needed soon"). Version numbers are assigned when a PR merges, not in advance. A post-2.0 feature that changes the data model heavily may get its own `a`/`rc` pre-releases.

**Migration policy:** v1 used the `ipl` app (migrations 0001–0063); v2 restarted at `src/experiments/migrations/0001`, so v1 → v2 is not a migration upgrade (the README tells v1 users to stay on v1.0.2).
- Within an unmerged PR, edit its own migration in place.
- From `v2.0.0a4` on, merged migrations aren't rewritten; changes go in new migrations. If an alpha still needs a database reset, the release notes say so.
- At rc1, reset the v2 history: delete `0001`–`00NN`, regenerate `0001_initial` with `makemigrations`, and fold the data migrations still needed on a fresh database (e.g. `0005_create_default_filer_folders`, `0006_add_r_script_to_filer_instruments`) into one hand-written `0002` RunPython migration. Delete `tests/test_integration/test_migrations.py` (it tests `0020`'s calibration-flag data step, which the reset removes). Reset the test server. Release notes say alpha/beta databases must be recreated: export experiments from the admin first, then import them.
- From 2.0.0, migrations are append-only.

**Release checklist (every tag)**
1. Main is green (tests and docs build).
2. Bump `pyproject.toml` `version` and run `uv lock`, in a "Release vX" commit on main (skip if the version is already right, as for a4, bumped in #39).
3. Tag `vX` on that commit and push the tag.
4. From `v2.0.0b1` on (skip for alphas, which are tag-only): create the GitHub Release from the tag (`--prerelease` for b/rc). Start from the auto-generated notes and add **Highlights**, **Breaking changes / migration notes**, and **Upgrading** (Docker tag to pull, whether a database reset is needed).
5. Update the Status column in the Suggested PR Sequence table.

**One-off fixes**
- ~~Before a4: replace the hardcoded `release = "v2.0.0"` in `docs/source/conf.py` with the installed package version, so the docs show the version they were built from.~~ Done in #43.
- At 2.0.0: point Docker `latest` at the newest stable tag instead of the tip of main (`flavor: latest=auto` in `publish.yaml`), and add an `edge` tag for main, so production users pulling `latest` get a release.
- At 2.0.0: change the README banner from "v2 in development" to stable, and point v1 users at the 2.0.0 install docs.
