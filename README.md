# Goa misinformation watch

A briefing dashboard on recent misinformation in Goa, India, for Government of Goa officials. It shows fact-checked false claims, official clarifications, police and court actions, and the laws and data that apply. Every item links to its source.

**Live site:** https://chuggu12.github.io/goa-misinformation-dashboard/

This is an independent prototype built from public reports. It is not an official Government of Goa publication.

## How the data works

The page has no data built in. It reads `data/goa_misinformation.csv` each time it opens, so to update the dashboard you only edit that file and push. GitHub Pages republishes in about a minute.

Each row is one development. The columns are:

| Column | What goes in it |
| --- | --- |
| `date` | Date of the event or report, as `YYYY-MM-DD` (or `YYYY-MM` if only the month is known). `DD-MM-YYYY` also works. |
| `kind` | One of `fact-check`, `enforcement` (police and courts), `official-response` (clarifications, advisories), `incident`, `policy-legal`, `data` |
| `theme` | One of `fake-govt-notice`, `deepfake-ai`, `scams-fraud`, `politics-elections`, `communal-social`, `tourism`, `health`, `disaster-weather`, `environment`, `crime-safety`, `governance-law`, `other` |
| `title` | Short neutral headline. Never state a false claim as if it were true. |
| `summary` | One or two sentences: the claim or event, and the facts or action taken |
| `platform` | Where it spread, such as WhatsApp, Facebook, X, Instagram, YouTube, or `n/a` |
| `verdict` | For fact-checks: False, Misleading, Altered, AI-generated and so on. Otherwise `n/a` |
| `goa_link` | How the item concerns Goa |
| `source_name`, `source_url` | The outlet and the exact link to the report |
| `second_source_url` | Optional second report |
| `verified_on` | The date someone last checked the row against its source |

Rows with `kind` set to `policy-legal` or `data` appear under "Laws, rules and data to cite". All other rows appear in the charts and the list of developments.

Editing in Excel works. Save as "CSV UTF-8", and if Excel changes the dates to another format, use `DD-MM-YYYY`.

Do not add the names of private individuals (victims or accused people) to the dataset.

## Run it on your computer

The page loads the CSV over HTTP, so opening `index.html` straight from disk does not work. From this folder, run:

```
python -m http.server 8000
```

Then open http://localhost:8000.

Made by [Ankit Anand](https://github.com/Chuggu12)
