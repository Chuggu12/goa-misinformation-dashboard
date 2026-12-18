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

## News watch (automatic)

A scheduled GitHub Actions workflow (`.github/workflows/news.yml`) runs `scripts/collect_news.py` every 30 minutes. It reads the public news feeds of Goa outlets and fact-checkers listed in `scripts/news_sources.json`. It keeps headlines about misinformation and scams from Goa outlets (which also report on other places), and fact-checks and national stories that mention Goa, and adds new ones to `data/news_auto.csv`. The page shows them in the "News watch" section. No person checks them, and they are not part of the verified counts.

- **The sheet** opens in Excel. Set a row's `status` to `hide` to hide it on the page, or to `added` once you have copied it into `data/goa_misinformation.csv`. Save it as "CSV UTF-8" so symbols like ₹ survive. A plain "CSV" save is usually read too: the page and the next check read it, minus any symbols Excel could not store, and the next check saves the sheet as UTF-8 again. If the check then stops with "not UTF-8", open that plain "CSV" save in Excel and save it as "CSV UTF-8". The collector never edits rows that are already there; once the sheet passes 2,000 rows it drops the oldest. Columns and keywords are explained in [scripts/README.md](scripts/README.md).
- **Publishing.** The repository's Pages source is "GitHub Actions". `site.yml` ("Publish site") publishes the site after every push to `main`, usually within a minute or two, and checks the news once on the way. `news.yml` publishes after each 30-minute check. Both run the steps in `publish.yml`, one run at a time. A run that was waiting can show as "cancelled" when a newer run takes its place; the newer run publishes the latest `main`.
- **Pulling first.** The checks save the sheet back to `main`, as often as every 30 minutes. Run `git pull` just before you edit, and commit and push soon after. If `git push` is refused, run `git pull --no-rebase --no-edit`, then `git push` again (`--no-rebase` makes git merge whatever its settings say, and without `--no-edit` it opens a text editor for the merge note). Never force-push.
- **If `git pull --no-rebase --no-edit` reports a conflict** in `data/news_auto.csv` (most likely when you edit the newest row while a check adds rows above it), take GitHub's copy with `git checkout origin/main -- data/news_auto.csv`, make your change again, then run `git add data/news_auto.csv`, `git commit --no-edit` and `git push`. For a change to one or two rows, it is simpler to edit the file on github.com (the pencil button), which starts from the latest copy.
- **Delays.** GitHub may start scheduled runs late when it is busy. If the repository has had no activity for 60 days, GitHub switches the 30-minute checks off; your pushes still publish the site, and the section warns that its last check is old. To turn the checks back on, open the Actions tab, choose "News watch (every 30 minutes)" and select "Enable workflow". To check and publish now, choose "Publish site", then "Run workflow".
- **If a check fails** (for example, the sheet or `scripts/news_sources.json` can't be read), the site is still published, the section says the latest check could not finish, and the run is marked failed so GitHub emails you, once for each failed run (up to every 30 minutes). Setting `NEWS_WATCH` to `off` (next point) stops the checks and the emails until it is fixed. A sheet with a damaged character usually stops the check too, rather than have its accents garbled. Follow what the error message says (open the failed run on the Actions tab): it tells you whether saving the sheet again from Excel is safe, or whether to restore the last good copy and make your edit again. To restore it on github.com, open `data/news_auto.csv` and choose History; or run `git log --oneline -- data/news_auto.csv`, then `git checkout <commit> -- data/news_auto.csv` with the commit before the damage.
- **To pause collecting** while your own edits still publish: Settings, then Secrets and variables, Actions, Variables, and add a repository variable `NEWS_WATCH` with the value `off`. The section then says checking is paused. Delete the variable to start again.
- **To stop only the 30-minute checks**, open the Actions tab, choose "News watch (every 30 minutes)", click the "···" button (Show workflow options) and select "Disable workflow". Pushes still publish the site, and still check the news once each; add `NEWS_WATCH` (above) to stop that too.
- **To take the site off Actions completely**, first set Settings, Pages, Source back to "Deploy from a branch" (`main`, `/ (root)`), then disable both "News watch (every 30 minutes)" and "Publish site" on the Actions tab (each through its "···" button, Show workflow options). Without the first step, later pushes would not be published. The section then says it is not known when the list was last checked.
- The first rows were collected on 18 December 2026 from the same sites' search and topic feeds, going back 60 days.

## Run it on your computer

The page loads its data over HTTP, so opening `index.html` straight from disk does not work. The code is in `assets/js/dashboard.js` (page) and `assets/js/quiz.js` (quiz), with styles in `assets/css/`. From this folder, run:

```
python -m http.server 8000
```

Then open http://localhost:8000.

Made by [Ankit Anand](https://github.com/Chuggu12)
