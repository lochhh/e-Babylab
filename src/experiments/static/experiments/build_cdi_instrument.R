# Build a CDI instrument package (.cdi.zip) for e-Babylab from Wordbank data.
#
# 1. Sign up for a free Redivis account (https://redivis.com) and get an API token (required by
#    wordbankr, https://langcog.github.io/wordbankr/) with data read scopes (data.metadata and
#    data) from https://redivis.com/workspace/settings/tokens. Set it as the environment variable
#    REDIVIS_API_TOKEN (for example in ~/.Renviron: REDIVIS_API_TOKEN=...).
# 2. Set LANGUAGE, FORM and MEASURE below (or pass them as arguments), then run:
#      Rscript build_cdi_instrument.R "English (American)" WS production
#    LANGUAGE is Wordbank's language name (see wordbankr::get_instruments()). FORM is WS or WG.
#    MEASURE is production, or comprehension for WG.
# 3. Upload the .cdi.zip it writes on e-Babylab's Instrument admin page.
#
# The script installs the R packages it needs. Small instruments take a few minutes; the largest
# can take 15 minutes or more, depending on the computer.
#
# Optional environment variables:
#   OUT_DIR             where to write the package (default: the current directory)
#   INPUT_DIR           read admin.csv, responses.csv and items.csv from this directory instead of
#                       downloading from Wordbank (columns as written by the export step below)
#   WORDBANK_RETRIEVED  date the data was retrieved, YYYY-MM-DD (default: today)

LANGUAGE <- "Norwegian"
FORM <- "WS"
MEASURE <- "production"

SPLIT_SEED <- 1
SCRIPT_VERSION <- "1"
ITEM_THRESHOLD <- 5 # norm cells need more than this many children
SMOOTH_FLOOR <- 20 # smoothed means and SDs are at least this

env_or <- function(name, default) {
  value <- Sys.getenv(name, "")
  if (nzchar(value)) value else default
}
args <- commandArgs(trailingOnly = TRUE)
LANGUAGE <- if (length(args) >= 1) args[1] else env_or("LANGUAGE", LANGUAGE)
FORM <- toupper(if (length(args) >= 2) args[2] else env_or("FORM", FORM))
MEASURE <- tolower(if (length(args) >= 3) args[3] else env_or("MEASURE", MEASURE))
INPUT_DIR <- Sys.getenv("INPUT_DIR", "")
OUT_DIR <- env_or("OUT_DIR", ".")
RETRIEVED <- env_or("WORDBANK_RETRIEVED", format(Sys.Date()))

if (!(FORM %in% c("WS", "WG"))) stop("FORM must be WS or WG.", call. = FALSE)
if (!(MEASURE %in% c("production", "comprehension"))) {
  stop("MEASURE must be production or comprehension.", call. = FALSE)
}
if (FORM == "WS" && MEASURE == "comprehension") {
  stop("WS forms only measure production.", call. = FALSE)
}

needed <- c("dplyr", "tidyr", "readr", "mirt", "jsonlite", "zip", "openssl")
if (!nzchar(INPUT_DIR)) needed <- c(needed, "wordbankr")
# Keep a CRAN mirror R is already set up with (e.g. the prebuilt Linux binaries in rocker images,
# which need no compilers or system libraries); otherwise use the main CRAN mirror.
cran <- unname(getOption("repos")["CRAN"])
if (length(cran) != 1 || is.na(cran) || cran == "@CRAN@") cran <- "https://cloud.r-project.org"
missing <- needed[!vapply(needed, requireNamespace, logical(1), quietly = TRUE)]
if (length(missing)) install.packages(missing, repos = cran, quiet = TRUE)
if (!nzchar(INPUT_DIR) && !requireNamespace("redivis", quietly = TRUE)) {
  install.packages("redivis", repos = c("https://langcog.r-universe.dev", cran), quiet = TRUE)
}
suppressPackageStartupMessages({
  library(dplyr)
  library(tidyr)
  library(readr)
  library(mirt)
})
started <- Sys.time()
log_step <- function(...) cat(sprintf("[%s] ", format(Sys.time() - started, digits = 2)), ..., "\n", sep = "")

# --- 1. Export ----------------------------------------------------------------------------------

wordbank <- function(call) {
  tryCatch(call, error = function(e) {
    msg <- conditionMessage(e)
    if (grepl("insufficient_scope|403", msg)) {
      stop("Your Redivis token needs data read scopes (data.metadata and data). Create a token with ",
           "those scopes and set it as REDIVIS_API_TOKEN.\nRedivis said: ", msg, call. = FALSE)
    }
    stop(e)
  })
}

export_wordbank <- function(language, form, measure) {
  if (!nzchar(Sys.getenv("REDIVIS_API_TOKEN"))) {
    stop("REDIVIS_API_TOKEN is not set. Wordbank data needs a Redivis API token with data read scopes ",
         "(data.metadata and data); see the instructions at the top of this script.", call. = FALSE)
  }
  admin <- wordbank(wordbankr::get_administration_data(language, form, include_demographic_info = TRUE))
  items <- wordbank(wordbankr::get_item_data(language, form)) %>%
    filter(item_kind == "word") %>%
    mutate(item_id = as.integer(gsub("item_", "", item_id)))
  dat <- wordbank(wordbankr::get_instrument_data(language, form)) %>%
    mutate(item_id = as.integer(gsub("item_", "", item_id))) %>%
    filter(item_id %in% items$item_id)
  dat <- if (measure == "production") {
    dat %>% mutate(value = as.integer(value %in% c("produces", "yes", "sometimes", "often")))
  } else {
    dat %>% mutate(value = as.integer(!(value %in% c("no", "never", "not yet", "") | is.na(value))))
  }
  recomputed <- dat %>% group_by(data_id) %>% summarise(words = sum(value), .groups = "drop")
  admin <- admin %>%
    left_join(recomputed, by = "data_id") %>%
    mutate(total = ifelse(is.na(.data[[measure]]), words, .data[[measure]]))
  list(
    admin = admin %>% select(data_id, age, sex, total),
    responses = dat %>% select(data_id, item_id, value),
    items = items %>% select(item_id, item_definition, category)
  )
}

if (nzchar(INPUT_DIR)) {
  raw <- list(
    admin = read_csv(file.path(INPUT_DIR, "admin.csv"), show_col_types = FALSE),
    responses = read_csv(file.path(INPUT_DIR, "responses.csv"), show_col_types = FALSE),
    items = read_csv(file.path(INPUT_DIR, "items.csv"), show_col_types = FALSE)
  )
} else {
  raw <- export_wordbank(LANGUAGE, FORM, MEASURE)
}
admin <- raw$admin %>%
  filter(sex %in% c("Female", "Male"), !is.na(age), !is.na(total), data_id %in% raw$responses$data_id) %>%
  mutate(age = as.integer(age), total = as.integer(total)) %>%
  arrange(data_id)
resp <- raw$responses %>% filter(data_id %in% admin$data_id)
items <- raw$items %>% arrange(item_id)
max_total <- nrow(items) # full-CDI scores count every word item on the form

# Some words appear twice on a form (in different categories): label those with their category.
if ("category" %in% names(items)) {
  items <- items %>%
    group_by(item_definition) %>%
    mutate(item_definition = if (n() > 1) paste0(item_definition, " (", category, ")") else item_definition) %>%
    ungroup()
}
repeated <- unique(items$item_definition[duplicated(items$item_definition)])
if (length(repeated)) log_step("these words appear more than once: ", paste(repeated, collapse = ", "))
log_step(LANGUAGE, " ", FORM, " ", MEASURE, ": ", nrow(admin), " children, ", nrow(items), " words")

# --- 2. Split -----------------------------------------------------------------------------------

set.seed(SPLIT_SEED)
train_ids <- admin %>% group_by(age, sex) %>% slice_sample(prop = 0.8) %>% pull(data_id)
admin <- admin %>% mutate(split = ifelse(data_id %in% train_ids, "train", "test"))

d_all <- resp %>% inner_join(admin %>% select(data_id, age, sex, total, split), by = "data_id")

# Ages too thin to fit are left out: an age needs, for each sex and answer (yes/no), at least one
# word with more than ITEM_THRESHOLD children, in both the full data and the training split.
# Children whose age is left out are scored with the nearest age that has norms.
fittable_ages <- function(d) {
  d %>%
    filter(total != 0) %>%
    count(sex, value, age, item_id) %>%
    filter(n > ITEM_THRESHOLD) %>%
    distinct(sex, value, age) %>%
    count(age) %>%
    filter(n == 4) %>%
    pull(age)
}
kept_ages <- intersect(fittable_ages(d_all), fittable_ages(d_all %>% filter(split == "train")))
thin <- setdiff(sort(unique(admin$age)), kept_ages)
if (length(thin)) log_step("leaving out ages with too few children: ", paste(thin, collapse = ", "))
admin <- admin %>% filter(age %in% kept_ages)
d_all <- d_all %>% filter(age %in% kept_ages)
if (!nrow(admin)) stop("No age has enough children to fit norms.", call. = FALSE)

# Words that everyone (or no one) knows can't be fitted by the 2PL model, so they are left out.
varies <- function(d) d %>% group_by(item_id) %>% summarise(v = n_distinct(value) > 1, .groups = "drop") %>%
  filter(v) %>% pull(item_id)
keep <- intersect(varies(d_all), varies(d_all %>% filter(split == "train")))
dropped <- setdiff(items$item_id, keep)
if (length(dropped)) log_step("leaving out ", length(dropped), " word(s) with no variance: ",
                              paste(items$item_definition[items$item_id %in% dropped], collapse = ", "))
items <- items %>% filter(item_id %in% keep)
d_all <- d_all %>% filter(item_id %in% items$item_id)
word_ids <- items$item_id
n_words <- length(word_ids)
ages <- sort(unique(admin$age))

# --- 3. Norms -----------------------------------------------------------------------------------

fit_norms <- function(d, kids) {
  # Polynomial degree per age: MAD of full-CDI scores (both sexes) < 100 -> linear, else cubic.
  deg <- kids %>% group_by(age) %>% summarise(deg = ifelse(mad(total) < 100, 1, 3), .groups = "drop")
  # Closed-form normal fits of full-CDI scores (zeros removed) per sex x response x age x word.
  fits <- d %>%
    filter(total != 0) %>%
    group_by(sex, value, age, item_id) %>%
    summarise(n = n(), m = mean(total), s = sqrt(mean((total - mean(total))^2)), .groups = "drop") %>%
    mutate(m = ifelse(n > ITEM_THRESHOLD, m, NaN), s = ifelse(n > ITEM_THRESHOLD, s, NaN))
  # Difficulty order per age: proportion knowing each word, rounded to 2 dp, ties in word id order.
  perc <- d %>% group_by(age, item_id) %>% summarise(perc = round(mean(value), 2), .groups = "drop")
  smooth <- function(g, key) {
    p <- perc %>% filter(age == key$age) %>% arrange(item_id)
    ord <- p$item_id[order(p$perc)]
    g <- tibble(item_id = ord) %>% left_join(g, by = "item_id")
    k <- deg$deg[deg$age == key$age]
    x <- seq_along(ord)
    fit1 <- function(y) {
      if (!any(is.finite(y))) return(rep(NaN, length(ord)))
      pmax(SMOOTH_FLOOR, predict(lm(y ~ poly(x, k, raw = TRUE)), newdata = data.frame(x = x)))
    }
    tibble(item_id = ord, mean = fit1(g$m), sd = fit1(g$s))
  }
  fits %>%
    group_by(sex, value, age) %>%
    group_modify(smooth) %>%
    ungroup() %>%
    transmute(word_id = item_id, sex, age, response = value, mean, sd)
}

fit_irt <- function(d) {
  X <- d %>%
    select(data_id, item_id, value) %>%
    pivot_wider(names_from = item_id, values_from = value) %>%
    select(all_of(as.character(word_ids)))
  model <- mirt(as.data.frame(X), 1, itemtype = "2PL", method = "EM", SE = FALSE, verbose = FALSE)
  cf <- coef(model, IRTpars = TRUE, simplify = TRUE)$items
  tibble(word_id = as.integer(colnames(X)), a = cf[, "a"], b = cf[, "b"])
}

mirtCluster(max(1, parallel::detectCores() - 1))
d_train <- d_all %>% filter(split == "train")
norms <- bind_rows(
  fit_norms(d_all, admin) %>% mutate(fit = "all"),
  fit_norms(d_train, admin %>% filter(split == "train")) %>% mutate(fit = "train")
)
log_step("norms done")
irt <- bind_rows(fit_irt(d_all) %>% mutate(fit = "all"), fit_irt(d_train) %>% mutate(fit = "train"))
log_step("IRT done")

grid <- expand_grid(fit = c("all", "train"), word_id = word_ids, sex = c("Female", "Male"), age = ages,
                    response = 0:1)
norms <- grid %>% left_join(norms, by = c("fit", "word_id", "sex", "age", "response"))
gaps <- norms %>% filter(!is.finite(mean) | !is.finite(sd)) %>% distinct(fit, sex, age, response)
if (nrow(gaps)) {
  stop("Too few children to fit norms for: ",
       paste(sprintf("%s fit, %s, %d months, response %d", gaps$fit, gaps$sex, gaps$age, gaps$response),
             collapse = "; "), call. = FALSE)
}

# --- 4. Package ---------------------------------------------------------------------------------

encode_answers <- function(bits) {
  bits <- c(bits, rep(0L, (4 - length(bits) %% 4) %% 4))
  digits <- colSums(matrix(bits, nrow = 4) * c(8L, 4L, 2L, 1L))
  paste(c(0:9, letters[1:6])[digits + 1], collapse = "")
}
answers <- d_all %>%
  select(data_id, item_id, value) %>%
  pivot_wider(names_from = item_id, values_from = value, values_fill = 0L) %>%
  right_join(admin %>% select(data_id), by = "data_id") %>%
  arrange(data_id)
answer_matrix <- as.matrix(answers[, as.character(word_ids)])
answer_matrix[is.na(answer_matrix)] <- 0L
children <- admin %>%
  arrange(data_id) %>%
  mutate(answers = apply(answer_matrix, 1, function(row) encode_answers(as.integer(row)))) %>%
  select(data_id, age, sex, total, split, answers)

dir.create(OUT_DIR, showWarnings = FALSE, recursive = TRUE)
staging <- tempfile("cdi-package-")
dir.create(staging)
write_csv(items %>% transmute(word_id = item_id, word = item_definition), file.path(staging, "words.csv"))
write_csv(children, file.path(staging, "children.csv"))
write_csv(norms %>% select(fit, word_id, sex, age, response, mean, sd), file.path(staging, "norms.csv"))
write_csv(irt %>% select(fit, word_id, a, b), file.path(staging, "irt.csv"))
meta <- list(
  language = LANGUAGE, form = FORM, measure = MEASURE, n_words = n_words, max_total = max_total,
  ages = as.list(ages),
  wordbank_retrieved = RETRIEVED, n_children = nrow(children), script_version = SCRIPT_VERSION,
  data_hash = paste(as.character(openssl::sha256(file(file.path(staging, "children.csv")))), collapse = ""),
  split_seed = SPLIT_SEED
)
jsonlite::write_json(meta, file.path(staging, "instrument.json"), auto_unbox = TRUE, pretty = TRUE,
                     digits = NA)

slug <- function(x) gsub("(^-+|-+$)", "", gsub("[^a-z0-9]+", "-", tolower(x)))
zipfile <- file.path(normalizePath(OUT_DIR), sprintf("%s-%s-%s-%s.cdi.zip", slug(LANGUAGE), tolower(FORM),
                                                     MEASURE, RETRIEVED))
zip::zip(zipfile, c("instrument.json", "words.csv", "children.csv", "norms.csv", "irt.csv"), root = staging)
log_step("wrote ", zipfile)
if (file.exists("/.dockerenv")) {
  # The path above is inside the container, so point Docker users at their own folder instead.
  log_step("(that path is inside the Docker container: the file is in the folder you mounted at ",
           normalizePath(OUT_DIR), ")")
}
