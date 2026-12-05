# Norwegian WS production fixture package

`norwegian-ws-production-2026-11-29-fixture.cdi.zip` is a small CDI instrument package for tests. It is cut from
`norwegian-ws-production-2026-11-29.cdi.zip`, a full package (not tracked) built with
`src/experiments/static/experiments/build_cdi_instrument.R` (script version 1) from Wordbank Norwegian WS production
data retrieved on 2026-11-29 (9,225 children, 731 words).

The cut keeps every word and both IRT fits, but only ages 22–24: their norms, and 40 children per age × sex
(32 from the training split and 8 from the test split, sampled with seed 1). That is 240 children, 48 of them
held out. `instrument.json` lists the three ages and the 240 children, and its `data_hash` is recomputed for the
cut `children.csv`.

## Rebuilding

1. Export Wordbank data and build the full package (needs a Redivis token with data read scopes in
   `REDIVIS_API_TOKEN`; `INPUT_DIR` can point at an earlier export instead):

   ```bash
   docker run --rm -v rlib:/usr/local/lib/R/site-library -v "$PWD":/w:ro -v "$OUT":/out -w /w \
     -e REDIVIS_API_TOKEN -e OUT_DIR=/out -e LANGUAGE=Norwegian -e FORM=WS -e MEASURE=production \
     rocker/r-ver:4 Rscript src/experiments/static/experiments/build_cdi_instrument.R
   ```

2. Cut the fixture with this script, run with the project's Python environment
   (`python cut.py FULL.cdi.zip norwegian-ws-production-2026-11-29-fixture.cdi.zip`):

   ```python
   """Cut the committed test fixture from a full Norwegian WS production package."""

   import hashlib, io, json, sys, zipfile

   import pandas as pd

   full, out = sys.argv[1], sys.argv[2]
   AGES = [22, 23, 24]
   with zipfile.ZipFile(full) as src:
       meta = json.loads(src.read("instrument.json"))
       kids = pd.read_csv(
           io.BytesIO(src.read("children.csv")),
           dtype={"answers": str},
           keep_default_na=False,
       )
       norms = pd.read_csv(io.BytesIO(src.read("norms.csv")), keep_default_na=False)
       words, irt = src.read("words.csv"), src.read("irt.csv")
   kids = kids[kids.age.isin(AGES)]
   parts = [
       g.sample(n=32 if split == "train" else 8, random_state=1)
       for (_, _, split), g in kids.groupby(["age", "sex", "split"])
   ]
   children = pd.concat(parts).sort_values("data_id").to_csv(index=False).encode()
   meta.update(
       ages=AGES,
       n_children=len(pd.concat(parts)),
       data_hash=hashlib.sha256(children).hexdigest(),
   )
   with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as dst:
       dst.writestr("instrument.json", json.dumps(meta, indent=2))
       dst.writestr("words.csv", words)
       dst.writestr("children.csv", children)
       dst.writestr("norms.csv", norms[norms.age.isin(AGES)].to_csv(index=False))
       dst.writestr("irt.csv", irt)
   print(meta["n_words"], meta["n_children"])
   ```

## Reference runs

`reference_runs.json` records, for 12 fixture children, the items `experiments.cdi.cat` asks in a 50-item test
(answered with each child's Wordbank answers) and the mode after 10, 25 and 50 items, together with the
`METHOD_REVISION` it was made with. Per age there is one late talker (near the 10th percentile), one child near the
90th percentile and two in between, alternating sexes. `tests/test_unit/test_cdi_cat.py` checks them. When a change
deliberately moves them, regenerate the file and increment `METHOD_REVISION` in the same change. Regenerate with this
script, run from `src/` with the project's Python environment
(`python make_reference_runs.py norwegian-ws-production-2026-11-29-fixture.cdi.zip reference_runs.json`):

```python
"""Write reference_runs.json: 12 fixture children run through cdi.cat (50 items)."""

import json, sys

import numpy as np

from experiments.cdi import cat
from experiments.cdi.package import read_package

fixture, out = sys.argv[1], sys.argv[2]
package = read_package(open(fixture, "rb").read())
cohort = package.cohort
bank = cat.make_item_bank(*package.irt("all"))
picks = []
for k, age in enumerate(package.ages):
    at_age = cohort.age == age
    low, high = np.percentile(cohort.total[at_age], [10, 90])
    # Alternate which sex gets the late talker and which the high-vocabulary child.
    plan = [("Female", "low"), ("Female", "mid"), ("Male", "high"), ("Male", "mid")]
    if k % 2:
        plan = [("Male", "low"), ("Male", "mid"), ("Female", "high"), ("Female", "mid")]
    for sex, kind in plan:
        rows = np.flatnonzero(at_age & (cohort.sex == sex))
        totals = cohort.total[rows]
        if kind == "low":
            candidates = rows[totals < low]
        elif kind == "high":
            candidates = rows[totals > high]
        else:
            candidates = rows[(totals >= low) & (totals <= high)]
        target = {"low": low, "high": high, "mid": np.median(totals)}[kind]
        candidates = [c for c in candidates if c not in picks]
        picks.append(
            min(
                candidates,
                key=lambda c: (abs(cohort.total[c] - target), cohort.data_id[c]),
            )
        )
cases = []
for i in picks:
    items, responses = cat.simulate_test(bank, cohort.answers[i], 50)
    modes = cat.modes_after_each_item(
        package.norms("all", str(cohort.sex[i]), int(cohort.age[i])),
        items,
        responses,
        package.max_total,
    )
    cases.append(
        {
            "data_id": int(cohort.data_id[i]),
            "age": int(cohort.age[i]),
            "sex": str(cohort.sex[i]),
            "total": int(cohort.total[i]),
            "items": items,
            "modes": {str(n): int(modes[n - 1]) for n in (10, 25, 50)},
        }
    )
json.dump(
    {"method_revision": cat.METHOD_REVISION, "cases": cases}, open(out, "w"), indent=1
)
print([(c["age"], c["sex"], c["total"], c["modes"]) for c in cases])
```
