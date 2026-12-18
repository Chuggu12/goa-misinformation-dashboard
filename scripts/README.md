# Goa news collector

`collect_news.py` reads public RSS and Atom feeds from news sites, keeps the headlines about misinformation or scams from Goa outlets, and fact-checks and national stories that mention Goa, and adds the new ones to `data/news_auto.csv`. A scheduled GitHub Actions job runs it every 30 minutes. The dashboard shows these rows as "headlines collected automatically, not checked by a person".

It needs Python 3.11 or newer and nothing else: no `pip install`.

## Run it

From the repository folder:

```
python scripts/collect_news.py
```

Options:

| Option | What it does |
| --- | --- |
| `--config FILE` | The sources and keywords file. Default: `scripts/news_sources.json` |
| `--data-dir DIR` | Where `news_auto.csv` and `news_status.json` are written. Default: `data` |
| `--offline DIR` | Read each source from `DIR/<source id>.xml` instead of the internet (no robots.txt check). A missing file counts as a failed source. |
| `--now 2026-12-18T05:00:00Z` | Pretend the run happens at this time (UTC). Used by the tests. |

It prints one line per source and a total. It exits with code 0 even when sources fail (the failures are listed in `news_status.json`), and with code 1 only when the config is invalid or a data file can't be read or written.

Place names come from `places.json` in the data folder (or `data/places.json` if the data folder has none).

Run the tests (they never use the internet):

```
python -m unittest discover -s scripts/tests -v
```

## Add or remove a source

Edit `scripts/news_sources.json`. Each source is one line in the `sources` list:

```json
{"id": "herald-goa", "name": "Herald Goa", "url": "https://www.heraldgoa.in/feed/", "type": "goa"}
```

- `id`: short name with only a-z, 0-9 and `-`. Must be unique.
- `name`: shown in the `source` column.
- `url`: the feed address (RSS 2.0, RSS 1.0 or Atom). Most WordPress sites have one at `/feed/`.
- `type`: decides which headlines are kept:
  - `goa`: a Goa outlet. Kept when a misinformation keyword matches.
  - `factcheck`: a fact-checker covering all of India. Kept when Goa or a Goa place is mentioned.
  - `national`: a national outlet. Kept only when both match.
- `timeout` (optional): seconds to wait for a slow site. Default 30.

To remove a source, delete its line (and the comma before it if it was last). Rows already collected from it stay in the sheet.

The collector respects each site's robots.txt and reads only public feeds.

NewsMobile (`https://www.newsmobile.in/feed/`) was removed on 18 December 2026: its site answers GitHub's servers with HTTP 403, although the feed opens from a home connection. The headline collected from it on the first day stays in the sheet.

## Keywords

The lists in `news_sources.json` are matched against the headline and the feed's short description. Matching ignores upper and lower case and works on whole words, so `Goa` does not match "Goal".

- A `*` at the end matches any ending: `scam*` matches scam, scams, scammer.
- A space in a phrase also matches a hyphen or several spaces: `fact check` matches "fact-check".

| List | Use |
| --- | --- |
| `misinformation_keywords` | Words that mark a misinformation, scam or fact-check story |
| `goa_words` | Goa, Goan, Goans. Every place name and alias in `places.json` is added automatically. |
| `exclusion_keywords` | A headline with any of these is always dropped, to protect victims' privacy |
| `place_aliases` | Extra spellings for a place in `places.json`, such as `"Panjim": "Panaji"`. The name on the right must exist in `places.json`. |
| `theme_rules` | In order; the first rule with a matching word sets the `theme`. No match gives `other`. |
| `limits` | `max_age_days`: skip items older than this (items with no date are kept). `max_rows`: the sheet keeps only this many rows, dropping the oldest. `max_bytes`: a bigger feed fails. |

## The sheet: `data/news_auto.csv`

UTF-8 with BOM, so it opens correctly in Excel. Newest rows first.

| Column | Content |
| --- | --- |
| `found_at` | When the collector first saw the item (UTC) |
| `published` | The item's own date (UTC). Empty if the feed gave none. |
| `source` | The source `name` |
| `source_type` | `goa`, `factcheck` or `national` |
| `title` | The headline, cleaned of HTML, at most 300 characters |
| `url` | Link to the article, without tracking parameters such as `utm_source` |
| `theme` | The dashboard theme from `theme_rules` |
| `place` | A place from `places.json` when the headline names exactly one, otherwise empty |
| `matched` | Up to 5 keywords that matched, separated by `; ` (for fact-checkers and national outlets, also the Goa word) |
| `status` | See below |

The `status` column is yours to edit:

| Value | Meaning |
| --- | --- |
| `new` | Added by the collector. Shown on the dashboard. |
| `hide` | Hidden on the dashboard (not relevant, or a wrong match). |
| `added` | You copied it into the verified dataset, `data/goa_misinformation.csv`. |

The collector never edits an existing row, so your `status` values (in any capitals) and any columns you add yourself (for example `notes`) are kept; it only drops the oldest rows past `max_rows`. It does not add the same story twice: a link it already has (ignoring `www.`, tracking parameters and a trailing `/` or `/amp`) or the same long headline counts as already seen. When you edit the sheet in Excel, save it as "CSV UTF-8". A plain "CSV" save (the Windows code page) is usually read too, minus the symbols Excel could not store, and the next run saves the sheet as UTF-8 again. If the check then stops with "not UTF-8", open that plain "CSV" save in Excel and save it as "CSV UTF-8".

A run that finds nothing new leaves the file untouched.

## The status file: `data/news_status.json`

Written on every run: when it ran, how many sources worked, how many rows were added, and one entry per source with the number of items read, matched and added, and the error if it failed (for example `HTTP 503`, `timed out`, `blocked by robots.txt` or `robots.txt unreachable`).
