# Norwegian WS production fixture package

`norwegian-ws-production-fixture.cdi.zip` is a small CDI instrument package for tests. It is cut from a full
package built with `src/experiments/static/experiments/build_cdi_instrument.R` (script version 1) from Wordbank
Norwegian WS production data retrieved on 2026-11-27 (9,225 children, 731 words).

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
   (`python cut.py FULL.cdi.zip norwegian-ws-production-fixture.cdi.zip`):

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
