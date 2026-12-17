# Auction Data Scraping & Filtering Dashboard

Collects auction listings from a website **you are allowed to access automatically**, extracts
date/time, artist, estimate, size and insured value, stores them without duplicates, and lets you
filter, search, sort and export them in a Streamlit dashboard.

## Files

| File | Purpose |
|---|---|
| `scraper.py` | Polite fetching, parsing, cleaning, SQLite storage, de-duplication, scheduler, CLI |
| `filters.py` | Multi-filter logic, free-text search, sorting |
| `app.py` | Streamlit dashboard (filters, table, CSV/Excel export, scheduling controls) |
| `config.json` | Your site URL, User-Agent and CSS selectors |
| `sample_data/sample_auction_page.html` | **SAMPLE DATA** (fictional) for offline testing |
| `requirements.txt` | Dependencies |

## Setup in VS Code (step by step)

1. Install **Python 3.10+** and VS Code (with the *Python* extension).
2. `File > Open Folder...` and choose this folder.
3. Open a terminal (`Ctrl+` ` ) and create a virtual environment:
   - Windows: `python -m venv .venv` then `.venv\Scripts\activate`
   - macOS/Linux: `python3 -m venv .venv` then `source .venv/bin/activate`
4. Install dependencies: `pip install -r requirements.txt`
5. `Ctrl+Shift+P` > **Python: Select Interpreter** > choose `.venv`.
6. Try it with sample data: `streamlit run app.py`, then click **Load SAMPLE data** in the sidebar.

Sample rows are flagged `is_sample`, titled `[SAMPLE]`, sourced as `SAMPLE DATA`, and a warning banner
shows whenever they are present. Remove them with **Remove SAMPLE** (or `python scraper.py --clear-sample`).

## Connecting to a real auction site

1. **Check you may collect from it.** Read the site's Terms of Use and `https://<site>/robots.txt`.
   If an official API, feed or data export exists, prefer it. If you are unsure, ask the auction house.
2. Open `config.json` and set:
   - `start_url`: the listings page (the placeholder `example.com` is rejected on purpose).
   - `user_agent`: keep it honest and include a contact email.
   - `selectors`: CSS selectors for each field. In your browser, right-click a listing > *Inspect*
     to find them. `listing` is the element that wraps one lot; the others are looked up *inside* it.
     A selector can be a string (`".artist"`) or an object (`{"css": "time", "attr": "datetime"}`).
   - `next_page_selector`, `max_pages`, `request_delay_seconds` for pagination and politeness.
3. Test: `python scraper.py --once`, or use **Collect from website now** in the dashboard.

You can also save a page from your browser (*Save as > HTML*) and test selectors offline with
`python scraper.py --html-file saved_page.html`.

### What the scraper will NOT do
- It obeys `robots.txt` and its Crawl-delay (switch off only if you have explicit permission).
- It **stops** on HTTP 401/403/429, login redirects, or CAPTCHA / bot-check pages and tells you why.
  It never logs in, solves CAPTCHAs, rotates proxies or disguises itself.
- It does not run JavaScript. If the site only renders listings via JavaScript, look for the JSON/API
  endpoint the site officially provides, or ask the site for a feed.

## Running

| Goal | Command |
|---|---|
| Dashboard | `streamlit run app.py` |
| One collection | `python scraper.py --once` |
| Repeat every 60 min | `python scraper.py --schedule 60` |
| Load / remove sample data | `python scraper.py --sample` / `--clear-sample` |

**Scheduling options**
- *In the dashboard:* sidebar > **Auto-collect while this app is running**.
- *Command line:* `python scraper.py --schedule 60` (keep the terminal open).
- *Unattended:* use Windows Task Scheduler or cron to run `python scraper.py --once` (for example daily).

## Filters, search, sort, export

- Filters (all combined with AND): auction date range, artist (pick and/or "contains"), currency,
  estimate (low / high / midpoint), longest side in cm, insured value.
- **Keep listings with missing values** is off by default: if you filter on insured value, lots with
  no insured value are hidden rather than guessed. Turn it on to keep them.
- Search looks across artist, title, lot, estimate text, size text and insured text (all words must match).
- Sort by date, artist, estimate, insured value or size. Missing values always sort last.
- **Download CSV / Excel** exports exactly what the table currently shows.

## Data handling rules

- Missing or unreadable values stay **blank**. Nothing is estimated, averaged or filled in.
- A single estimate (`$4,500`) is stored as low = high = 4,500. "Estimate on request" gives no numbers.
- The midpoint exists only when both ends are known.
- Insured value is stored as a number only when the site shows one amount; the original text is always kept.
- Dates need a year and a day; otherwise they stay blank. Time-zone offsets are dropped (site wall-clock time kept).
- Sizes are converted to cm. The unit must be clear (`in`, `"`, `cm`, `mm`); otherwise dimensions stay blank.
  Order is assumed to be height × width × depth. The "size" filter uses the longest *known* side.
- **No currency conversion** is done. Filter by currency when comparing values.
- **De-duplication:** each lot gets an ID from its URL (or, without a URL, lot number + date + artist + title).
  Re-collecting updates the existing row instead of adding another, and a blank new value never erases a stored one.

## Data location

`data/auctions.db` (SQLite) and `data/scraper.log`, created automatically. Delete `data/auctions.db` to start fresh.

## Troubleshooting

- *"No listings matched selectors.listing"* - the page structure differs from your selectors, or the
  content is loaded by JavaScript.
- *"Access blocked"* - the site refuses automated access. Respect that; contact the site or use an official API.
- *Dashboard shows nothing* - click **Load SAMPLE data** or run a collection first.
- *Number inputs show no value* - leave them empty to disable a filter.
