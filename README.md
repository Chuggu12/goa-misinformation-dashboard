# Goa misinformation watch

A briefing dashboard on recent misinformation in Goa, India, for Government of Goa officials. It shows fact-checked false claims, official clarifications, police and court actions, and the laws and data that apply. Every item links to its source.

What you can do on the page:

- Select any count, month, theme, platform or place (on the map or in the photo tiles) to filter the whole page. Each filter shows as a chip you can remove.
- Open any development for its full details, its sources and Previous/Next buttons.
- Copy a link to the current view, or to one development. The filters live in the address, so the link opens the same view.
- Take the "Check before you share" true-or-false quiz, built from the dataset.
- Switch between light and dark themes.

**Live site:** https://chuggu12.github.io/goa-misinformation-dashboard/

This is an independent prototype built from public reports. It is not an official Government of Goa publication.

## How the data works

The page has no data built in. It reads `data/goa_misinformation.csv` each time it opens, so to update the dashboard you only edit that file and push. GitHub Pages republishes in about a minute.

Each row is one development. The columns are:

| Column | What goes in it |
| --- | --- |
| `date` | Date of the event or report, as `YYYY-MM-DD` (or `YYYY-MM` if only the month is known). `DD-MM-YYYY` also works. A row whose date can't be read, or that has no title, is left out, and the page footer says how many were left out. |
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
| `place` | Optional. The one Goa town or area the report ties the development to: where it happened, where the claim said it happened, or the office that acted. Use a name from `data/places.json`, such as `Calangute`, `Panaji` or `Vasco da Gama`. Leave it blank when the item is statewide or names no single place. |

Rows with `kind` set to `policy-legal` or `data` appear under "Laws, rules and data to cite". All other rows appear in the charts, the map and the list of developments.

### The quiz

`data/quiz.csv` holds the "Check before you share" questions, shown in file order. The columns are:

| Column | What goes in it |
| --- | --- |
| `statement` | A claim people may have seen or heard. Anchor it in time or place so it can't be read two ways. |
| `answer` | `True` or `False` |
| `explanation` | One or two sentences on what the source found, using only facts the source supports |
| `source_url` | The report's link. When it matches a row's `source_url` in the dataset, the quiz offers "Open in the dashboard". |

### Map and photos

- `data/places.json` holds the map outline of Goa and the location of each place. The outline comes from geoBoundaries and the place locations from OpenStreetMap, so this file is shared under the [ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/). To map a new place, add an entry with its name, latitude and longitude.
- `data/photos.json` lists the header photo and one photo per place, with author and licence. The photos are in `assets/img/`. All come from Wikimedia Commons under CC BY or CC BY-SA licences, so keep the credits on the page if you change them. The photos show the places, not the events.

Editing in Excel works. Save as "CSV UTF-8", and if Excel changes the dates to another format, use `DD-MM-YYYY`.

Do not add the names of private individuals (victims or accused people) to the dataset.

## Run it on your computer

The page loads its data over HTTP, so opening `index.html` straight from disk does not work. The code is in `assets/js/dashboard.js` (page) and `assets/js/quiz.js` (quiz), with styles in `assets/css/`. From this folder, run:

```
python -m http.server 8000
```

Then open http://localhost:8000.

Made by [Ankit Anand](https://github.com/Chuggu12)
