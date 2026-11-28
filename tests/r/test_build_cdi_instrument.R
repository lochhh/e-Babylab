# Tests for src/experiments/static/experiments/build_cdi_instrument.R.
#
# Runs the builder on the tiny synthetic export in tests/r/fixture_export and checks the package it
# writes. The export has 10 words (word 10 is answered "yes" by every child) and children aged 20, 21
# and 23 months (50 per sex), plus 2 per sex at 22 months: too few to fit, so 22 is left out.
#
# Usage (from the repository root): Rscript tests/r/test_build_cdi_instrument.R

suppressPackageStartupMessages({
  library(dplyr)
  library(readr)
  library(jsonlite)
})

script <- "src/experiments/static/experiments/build_cdi_instrument.R"
fixture <- normalizePath("tests/r/fixture_export")
out <- tempfile("cdi-out-")
dir.create(out)

status <- system2(
  "Rscript", script,
  env = c(
    sprintf("INPUT_DIR=%s", fixture), sprintf("OUT_DIR=%s", out), "LANGUAGE=Test", "FORM=WS",
    "MEASURE=production", "WORDBANK_RETRIEVED=2026-11-27"
  )
)
stopifnot("builder exits 0" = status == 0)

zips <- list.files(out, pattern = "\\.cdi\\.zip$", full.names = TRUE)
stopifnot("one package, named <language>-<form>-<measure>-<date>" =
            identical(basename(zips), "test-ws-production-2026-11-27.cdi.zip"))
unz <- tempfile("cdi-unz-")
members <- utils::unzip(zips, exdir = unz)
stopifnot("exactly the five package files" = setequal(
  basename(members), c("instrument.json", "words.csv", "children.csv", "norms.csv", "irt.csv")
))
path <- function(name) file.path(unz, name)

meta <- fromJSON(path("instrument.json"))
keys <- c("language", "form", "measure", "n_words", "max_total", "ages", "wordbank_retrieved",
          "n_children", "script_version", "data_hash", "split_seed")
stopifnot("instrument.json has every key" = all(keys %in% names(meta)))
stopifnot(meta$language == "Test", meta$form == "WS", meta$measure == "production")
stopifnot(meta$wordbank_retrieved == "2026-11-27", meta$script_version == "1")
stopifnot("too-thin ages are left out" =
            identical(as.integer(meta$ages), c(20L, 21L, 23L)), meta$n_children == 300)

words <- read_csv(path("words.csv"), show_col_types = FALSE)
irt <- read_csv(path("irt.csv"), show_col_types = FALSE)
norms <- read_csv(path("norms.csv"), show_col_types = FALSE)
children <- read_csv(path("children.csv"), show_col_types = FALSE, col_types = cols(answers = "c"))

stopifnot("the no-variance word is dropped" = meta$n_words == 9, nrow(words) == 9, !(10 %in% words$word_id))
stopifnot("max_total counts every word item on the form" = meta$max_total == 10)
stopifnot("duplicate words are labelled with their category" =
            identical(words$word[match(c(2, 3), words$word_id)], c("w2 (sounds)", "w2 (animals)")),
          words$word[words$word_id == 1] == "w1")
stopifnot("no IRT or norms for dropped words" =
            !(10 %in% irt$word_id), !(10 %in% norms$word_id))
stopifnot("IRT for every word and fit" =
            nrow(irt) == 18, setequal(irt$fit, c("all", "train")), all(is.finite(irt$a)), all(is.finite(irt$b)))

grid <- expand.grid(fit = c("all", "train"), word_id = words$word_id, sex = c("Female", "Male"),
                    age = c(20, 21, 23), response = c(0, 1), stringsAsFactors = FALSE)
stopifnot("norms for every fit x word x sex x age x response" =
            nrow(norms) == nrow(grid),
          nrow(inner_join(grid, norms, by = c("fit", "word_id", "sex", "age", "response"))) == nrow(grid))
stopifnot("smoothed norms respect the floor of 20" = all(norms$mean >= 20), all(norms$sd >= 20))

# Smoothing runs over difficulty order: at age 20 (MAD < 100, so a linear fit), the smoothed means,
# sorted by the proportion of children knowing each word, are monotone.
resp <- read_csv(file.path(fixture, "responses.csv"), show_col_types = FALSE)
adm <- read_csv(file.path(fixture, "admin.csv"), show_col_types = FALSE)
perc <- resp %>% inner_join(adm, by = "data_id") %>% filter(age == 20, item_id %in% words$word_id) %>%
  group_by(item_id) %>% summarise(perc = round(mean(value), 2)) %>% arrange(item_id)
ord <- perc$item_id[order(perc$perc)]
for (s in c("Female", "Male")) for (r in c(0, 1)) {
  m <- norms %>% filter(fit == "all", sex == s, age == 20, response == r)
  d <- diff(m$mean[match(ord, m$word_id)])
  stopifnot("linear smoothing over difficulty order is monotone" = all(d >= -1e-9) || all(d <= 1e-9))
}

stopifnot("both splits present" = setequal(children$split, c("train", "test")))
stopifnot("children at left-out ages aren't packaged" = !(22 %in% children$age))
share <- children %>% group_by(age, sex) %>% summarise(p = mean(split == "train"), n = n(), .groups = "drop")
stopifnot("80% training share per age x sex" = all(abs(share$p - 0.8) <= 1 / share$n + 0.05))
stopifnot("split seed recorded" = meta$split_seed == 1)

decode <- function(hex, n) {
  bits <- unlist(lapply(strsplit(hex, "")[[1]], function(h) {
    v <- strtoi(h, 16L)
    c(v %/% 8, (v %/% 4) %% 2, (v %/% 2) %% 2, v %% 2)
  }))
  as.integer(bits[seq_len(n)])
}
stopifnot("answers hold ceiling(n_words / 4) hex digits" = all(nchar(children$answers) == ceiling(9 / 4)))
expected <- resp %>% filter(item_id %in% words$word_id)
for (i in seq_len(nrow(children))) {
  want <- expected %>% filter(data_id == children$data_id[i])
  want <- want$value[match(words$word_id, want$item_id)]
  stopifnot("answers decode back to the export" = identical(decode(children$answers[i], 9), as.integer(want)))
}

stopifnot("data_hash is the sha256 of children.csv" =
            meta$data_hash == as.character(openssl::sha256(file(path("children.csv")))))

cat("build_cdi_instrument.R: all checks passed\n")
