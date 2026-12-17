"""
scraper.py - Collect, clean and store auction listings.

Responsible behaviour built in:
  * Honours robots.txt (and its Crawl-delay) unless you switch it off yourself.
  * Identifies itself with a clear User-Agent and waits between requests.
  * STOPS (never works around) login walls, CAPTCHAs, 401/403/429 responses.
  * Never invents data: anything that cannot be read stays empty (NULL).

Usage:
    python scraper.py --sample            # load clearly-labelled SAMPLE data
    python scraper.py --once              # one real collection run (needs config.json)
    python scraper.py --schedule 60       # repeat every 60 minutes
    python scraper.py --clear-sample      # remove sample rows
"""
from __future__ import annotations

import argparse
import hashlib
import json
import logging
import re
import sqlite3
import sys
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Optional
from urllib.parse import urljoin, urlparse
from urllib.robotparser import RobotFileParser

import pandas as pd
import requests
from bs4 import BeautifulSoup
from dateutil import parser as dateparser
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
CONFIG_PATH = BASE_DIR / "config.json"
DB_PATH = DATA_DIR / "auctions.db"

log = logging.getLogger("auction_scraper")


# --------------------------------------------------------------------------- #
# Errors
# --------------------------------------------------------------------------- #
class ScraperError(Exception):
    """Any problem that stops a collection run."""


class AccessBlocked(ScraperError):
    """The site asked us not to proceed (robots.txt, login, CAPTCHA, 403/429...).

    We report this and stop. We never try to get around it.
    """


# --------------------------------------------------------------------------- #
# Configuration
# --------------------------------------------------------------------------- #
def load_config(path: Path | str = CONFIG_PATH) -> dict:
    path = Path(path)
    if not path.exists():
        raise ScraperError(f"Config file not found: {path}")
    try:
        cfg = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ScraperError(f"config.json is not valid JSON: {exc}") from exc
    for key in ("start_url", "user_agent", "selectors"):
        if key not in cfg:
            raise ScraperError(f"config.json is missing required key: '{key}'")
    if "listing" not in cfg["selectors"]:
        raise ScraperError("config.json: selectors.listing is required")
    cfg.setdefault("source_name", urlparse(cfg["start_url"]).netloc)
    cfg.setdefault("respect_robots_txt", True)
    cfg.setdefault("request_delay_seconds", 3)
    cfg.setdefault("timeout_seconds", 20)
    cfg.setdefault("max_pages", 5)
    return cfg


# --------------------------------------------------------------------------- #
# Cleaning / parsing helpers (pure functions, easy to test)
# --------------------------------------------------------------------------- #
_PLACEHOLDERS = {"", "n/a", "na", "-", "--", "—", "–", "tbd", "tba", "none", "null", "unknown"}


def clean_text(value: Any) -> Optional[str]:
    """Collapse whitespace; return None for empty/placeholder values."""
    if value is None:
        return None
    text = re.sub(r"\s+", " ", str(value).replace("\xa0", " ")).strip()
    return None if text.lower() in _PLACEHOLDERS else text


_CURRENCY_CODE = re.compile(r"\b(USD|EUR|GBP|CHF|JPY|HKD|CAD|AUD|CNY|SEK|DKK|NOK)\b", re.I)
_CURRENCY_SYMBOL = re.compile(r"([$£€¥])")
_NUM = re.compile(r"(\d{1,3}(?:,\d{3})+|\d+)(\.\d+)?(?:\s?([kKmM])(?![A-Za-z]))?")


def parse_money(text: Optional[str]) -> tuple[Optional[str], Optional[float], Optional[float]]:
    """Return (currency, low, high) from text like '$1,200 - $1,800'.

    * One number  -> low == high (the stated value).
    * Two or more -> the first two numbers are used as the range.
    * No numbers ('Estimate on request') -> (currency, None, None).
    Currency is reported as written (code if present, else the symbol). No FX conversion.
    """
    if not text:
        return None, None, None
    text = str(text)
    code = _CURRENCY_CODE.search(text)
    sym = _CURRENCY_SYMBOL.search(text)
    currency = code.group(1).upper() if code else (sym.group(1) if sym else None)

    values: list[float] = []
    for m in _NUM.finditer(text):
        val = float(m.group(1).replace(",", "") + (m.group(2) or ""))
        val *= {"k": 1e3, "m": 1e6}.get((m.group(3) or "").lower(), 1)
        values.append(val)
    if not values:
        return currency, None, None
    if len(values) == 1:
        return currency, values[0], values[0]
    pair = values[:2]
    return currency, min(pair), max(pair)


_NUMBER = r"(?:\d+(?:\.\d+)?(?:\s+\d+/\d+)?|\d+/\d+)"
_SEP = r"\s*(?:x|X|×|by)\s*"
_DIM_RE = re.compile(
    rf'({_NUMBER}){_SEP}({_NUMBER})(?:{_SEP}({_NUMBER}))?'
    rf'(?:\s*(cm|mm|in(?:ches|ch)?|["”″])(?![A-Za-z]))?',
    re.I,
)
_GLOBAL_UNIT_RE = re.compile(r'\b(cm|mm|inches|inch|in)\b|(["”″])', re.I)
_UNIT_SCALE = {"cm": 1.0, "mm": 0.1, "in": 2.54, "inch": 2.54, "inches": 2.54,
               '"': 2.54, "”": 2.54, "″": 2.54}


def _to_float(token: str) -> Optional[float]:
    """'24' -> 24.0, '24 1/2' -> 24.5, '1/2' -> 0.5"""
    try:
        total = 0.0
        for part in token.split():
            if "/" in part:
                num, den = part.split("/")
                total += float(num) / float(den)
            else:
                total += float(part)
        return total
    except (ValueError, ZeroDivisionError):
        return None


def parse_dimensions(text: Optional[str]) -> dict[str, Optional[float]]:
    """Parse '24 x 36 in', '60.9 x 91.4 cm', '18 1/2 x 24 x 1 1/2 in' into centimetres.

    Assumes the common auction order height x width x depth. If the unit cannot be
    determined unambiguously, nothing is returned (we do not guess).
    """
    empty: dict[str, Optional[float]] = {"height_cm": None, "width_cm": None, "depth_cm": None}
    if not text:
        return empty
    m = _DIM_RE.search(text)
    if not m:
        return empty
    unit = m.group(4)
    if unit:
        scale = _UNIT_SCALE.get(unit.lower())
    else:
        found = {(a or b).lower() for a, b in _GLOBAL_UNIT_RE.findall(text)}
        scales = {_UNIT_SCALE[u] for u in found if u in _UNIT_SCALE}
        scale = scales.pop() if len(scales) == 1 else None
    if scale is None:
        return empty
    nums = [_to_float(g) if g else None for g in (m.group(1), m.group(2), m.group(3))]
    h, w, d = [round(n * scale, 1) if n is not None else None for n in nums]
    return {"height_cm": h, "width_cm": w, "depth_cm": d}


def parse_datetime(raw: Optional[str]) -> Optional[str]:
    """Return 'YYYY-MM-DD HH:MM' (or 'YYYY-MM-DD' if no time was given), else None.

    Refuses to guess: a year and at least one more number (day) must be present.
    Time-zone offsets are dropped; the wall-clock time shown by the site is kept.
    """
    if not raw:
        return None
    raw = str(raw).strip()
    year_re = r"(?<!\d)(?:19|20)\d{2}(?!\d)"
    if not re.search(year_re, raw) or not re.search(r"\d", re.sub(year_re, "", raw, count=1)):
        return None
    try:
        parsed = dateparser.parse(raw, fuzzy=True)
    except (ValueError, OverflowError):
        return None
    parsed = parsed.replace(tzinfo=None)
    has_time = bool(re.search(r"\d{1,2}:\d{2}|\d\s?(?:am|pm)\b", raw, re.I))
    return parsed.strftime("%Y-%m-%d %H:%M" if has_time else "%Y-%m-%d")


def make_record_id(source: str, url: Optional[str], date: Optional[str], artist: Optional[str],
                   title: Optional[str], lot: Optional[str]) -> str:
    """Stable ID used to avoid duplicates (URL if available, else a field fingerprint)."""
    if url:
        key = "url|" + url.split("#")[0].strip().lower()
    else:
        parts = [source, lot, date, artist, title]
        key = "fields|" + "|".join((p or "").strip().lower() for p in parts)
    return hashlib.sha1(key.encode("utf-8")).hexdigest()


# --------------------------------------------------------------------------- #
# HTML extraction
# --------------------------------------------------------------------------- #
def extract(element, spec: Any) -> Optional[str]:
    """Pull one value out of a listing element using a selector spec.

    spec may be a CSS string, or {"css": "...", "attr": "href", "text_fallback": true}.
    """
    if not spec:
        return None
    if isinstance(spec, str):
        spec = {"css": spec}
    target = element.select_one(spec["css"]) if spec.get("css") else element
    if target is None:
        return None
    value = None
    if spec.get("attr"):
        value = target.get(spec["attr"])
        if isinstance(value, list):
            value = " ".join(value)
        if not value and not spec.get("text_fallback"):
            return None
    if not value:
        value = target.get_text(" ", strip=True)
    return clean_text(value)


def parse_listing(card, cfg: dict, base_url: str, is_sample: bool = False) -> Optional[dict]:
    sel = cfg["selectors"]
    source = "SAMPLE DATA" if is_sample else cfg["source_name"]

    raw_date = extract(card, sel.get("date"))
    artist = extract(card, sel.get("artist"))
    title = extract(card, sel.get("title"))
    lot = extract(card, sel.get("lot_number"))
    estimate_text = extract(card, sel.get("estimate"))
    size_text = extract(card, sel.get("size"))
    insured_text = extract(card, sel.get("insured_value"))
    link = extract(card, sel.get("link"))
    url = urljoin(base_url, link) if link else None

    if not any([artist, title, estimate_text, raw_date]):
        return None  # empty / decorative element

    when = parse_datetime(raw_date)
    currency, low, high = parse_money(estimate_text)
    ins_currency, ins_low, ins_high = parse_money(insured_text)
    # A single insured value only; if the site shows a range we keep the text but no number.
    insured_value = ins_low if (ins_low is not None and ins_low == ins_high) else None
    dims = parse_dimensions(size_text)

    return {
        "record_id": make_record_id(source, url, when, artist, title, lot),
        "source": source,
        "is_sample": 1 if is_sample else 0,
        "lot_number": lot,
        "auction_datetime": when,
        "artist": artist,
        "title": title,
        "estimate_text": estimate_text,
        "currency": currency,
        "estimate_low": low,
        "estimate_high": high,
        "size_text": size_text,
        **dims,
        "insured_text": insured_text,
        "insured_currency": ins_currency,
        "insured_value": insured_value,
        "url": url,
    }


def parse_page(html: str, base_url: str, cfg: dict, is_sample: bool = False
               ) -> tuple[list[dict], int, Optional[str]]:
    """Return (records, number_of_listing_elements_found, next_page_url)."""
    soup = BeautifulSoup(html, "html.parser")
    cards = soup.select(cfg["selectors"]["listing"])
    records: list[dict] = []
    for i, card in enumerate(cards, 1):
        try:
            rec = parse_listing(card, cfg, base_url, is_sample)
            if rec:
                records.append(rec)
        except Exception as exc:  # one bad card must not kill the run
            log.warning("Skipped listing #%d (parse error): %s", i, exc)

    next_url = None
    next_sel = cfg.get("next_page_selector")
    if next_sel:
        link = soup.select_one(next_sel)
        if link is not None and link.get("href"):
            candidate = urljoin(base_url, link["href"])
            if urlparse(candidate).netloc == urlparse(cfg["start_url"]).netloc:
                next_url = candidate
    return records, len(cards), next_url


# --------------------------------------------------------------------------- #
# Polite fetching
# --------------------------------------------------------------------------- #
_BLOCK_MARKERS = ("captcha", "are you a robot", "verify you are human", "access denied",
                  "unusual traffic", "checking your browser", "please log in", "sign in to continue")


def looks_blocked(html: str) -> bool:
    head = html[:30000].lower()
    return any(marker in head for marker in _BLOCK_MARKERS)


def build_session(cfg: dict) -> requests.Session:
    session = requests.Session()
    session.headers.update({"User-Agent": cfg["user_agent"], "Accept": "text/html,application/xhtml+xml"})
    # Retry only transient server errors. 403/429 are deliberately NOT retried.
    retry = Retry(total=3, backoff_factor=2, status_forcelist=(500, 502, 503, 504),
                  allowed_methods=("GET",), respect_retry_after_header=True)
    adapter = HTTPAdapter(max_retries=retry)
    session.mount("http://", adapter)
    session.mount("https://", adapter)
    return session


class RobotsGuard:
    """Checks robots.txt before every request."""

    def __init__(self, session: requests.Session, cfg: dict):
        self.session = session
        self.enabled = bool(cfg.get("respect_robots_txt", True))
        self.ua = cfg["user_agent"]
        self.timeout = cfg.get("timeout_seconds", 20)
        self.parser: Optional[RobotFileParser] = None
        self.crawl_delay: Optional[float] = None

    def _load(self, url: str) -> None:
        p = urlparse(url)
        robots_url = f"{p.scheme}://{p.netloc}/robots.txt"
        rp = RobotFileParser()
        try:
            resp = self.session.get(robots_url, timeout=self.timeout)
        except requests.RequestException as exc:
            raise ScraperError(f"Could not read {robots_url}: {exc}") from exc
        if resp.status_code in (401, 403):
            rp.disallow_all = True
        elif resp.status_code >= 500:
            raise ScraperError(f"robots.txt returned HTTP {resp.status_code}; not proceeding.")
        elif resp.status_code >= 400:
            rp.allow_all = True
        else:
            rp.parse(resp.text.splitlines())
        self.parser = rp
        self.crawl_delay = rp.crawl_delay(self.ua)

    def check(self, url: str) -> None:
        if not self.enabled:
            return
        if self.parser is None:
            self._load(url)
        if not self.parser.can_fetch(self.ua, url):
            raise AccessBlocked(f"robots.txt does not allow automated access to {url}. Stopping.")


def fetch_html(session: requests.Session, url: str, cfg: dict, robots: RobotsGuard) -> str:
    robots.check(url)
    try:
        resp = session.get(url, timeout=cfg["timeout_seconds"])
    except requests.RequestException as exc:
        raise ScraperError(f"Network error fetching {url}: {exc}") from exc

    if resp.status_code in (401, 403, 407, 429, 451):
        raise AccessBlocked(
            f"HTTP {resp.status_code} from {url}. The site is refusing or limiting automated "
            "access (login required / forbidden / rate-limited). Not retrying or working around it. "
            "Check the site's terms or look for an official API/data feed."
        )
    if resp.status_code >= 400:
        raise ScraperError(f"HTTP {resp.status_code} from {url}")

    final_path = urlparse(resp.url).path.lower()
    if re.search(r"/(log-?in|sign-?in|auth)\b", final_path) and final_path != urlparse(url).path.lower():
        raise AccessBlocked(f"{url} redirected to a login page ({resp.url}). Login is not bypassed.")
    if "html" not in resp.headers.get("Content-Type", "html").lower():
        raise ScraperError(f"{url} did not return HTML (Content-Type: {resp.headers.get('Content-Type')})")
    return resp.text


# --------------------------------------------------------------------------- #
# Scraping entry points
# --------------------------------------------------------------------------- #
def _placeholder_url(url: str) -> bool:
    host = urlparse(url).netloc.lower()
    return host in ("example.com", "www.example.com") or not host


def scrape_site(cfg: dict) -> list[dict]:
    """Walk the listing pages of the configured site (politely) and return records."""
    if _placeholder_url(cfg["start_url"]):
        raise ScraperError("Set a real 'start_url' in config.json (it still points to the placeholder).")

    session = build_session(cfg)
    robots = RobotsGuard(session, cfg)
    url: Optional[str] = cfg["start_url"]
    seen: set[str] = set()
    records: list[dict] = []

    for page_no in range(1, int(cfg["max_pages"]) + 1):
        if not url or url in seen:
            break
        seen.add(url)
        log.info("Fetching page %d: %s", page_no, url)
        html = fetch_html(session, url, cfg, robots)
        page_records, n_cards, next_url = parse_page(html, url, cfg)
        log.info("  %d listing elements, %d usable records", n_cards, len(page_records))

        if n_cards == 0:
            if looks_blocked(html):
                raise AccessBlocked("The page looks like a CAPTCHA / login / bot-check page. "
                                    "Stopping; this tool does not bypass those.")
            log.warning("No listings matched selectors.listing on %s - check config.json selectors.", url)
            break
        records.extend(page_records)
        url = next_url
        if url:
            delay = max(float(cfg["request_delay_seconds"]), robots.crawl_delay or 0)
            time.sleep(delay)
    return records


def scrape_html_file(path: Path | str, cfg: dict, is_sample: bool = False) -> list[dict]:
    """Parse a locally saved HTML page (no network). Used for sample data / offline testing."""
    html = Path(path).read_text(encoding="utf-8")
    records, _, _ = parse_page(html, cfg["start_url"], cfg, is_sample=is_sample)
    return records


# --------------------------------------------------------------------------- #
# Storage (SQLite) with de-duplication
# --------------------------------------------------------------------------- #
DB_COLUMNS = [
    "record_id", "source", "is_sample", "lot_number", "auction_datetime", "artist", "title",
    "estimate_text", "currency", "estimate_low", "estimate_high", "size_text",
    "height_cm", "width_cm", "depth_cm", "insured_text", "insured_currency", "insured_value", "url",
]

_SCHEMA = """
CREATE TABLE IF NOT EXISTS auctions (
    record_id TEXT PRIMARY KEY,
    source TEXT, is_sample INTEGER DEFAULT 0, lot_number TEXT, auction_datetime TEXT,
    artist TEXT, title TEXT, estimate_text TEXT, currency TEXT,
    estimate_low REAL, estimate_high REAL, size_text TEXT,
    height_cm REAL, width_cm REAL, depth_cm REAL,
    insured_text TEXT, insured_currency TEXT, insured_value REAL, url TEXT,
    first_seen TEXT, last_seen TEXT
)
"""


def connect(db_path: Path | str = DB_PATH) -> sqlite3.Connection:
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    conn.execute(_SCHEMA)
    return conn


def upsert_records(records: list[dict], db_path: Path | str = DB_PATH) -> tuple[int, int]:
    """Insert new records, merge repeats. Returns (inserted, duplicates_merged).

    A repeat never erases a stored value with a blank one (COALESCE keeps the old value).
    """
    if not records:
        return 0, 0
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    updates = ", ".join(f"{c}=COALESCE(excluded.{c}, auctions.{c})" for c in DB_COLUMNS if c != "record_id")
    sql = (
        f"INSERT INTO auctions ({', '.join(DB_COLUMNS)}, first_seen, last_seen) "
        f"VALUES ({', '.join(':' + c for c in DB_COLUMNS)}, :now, :now) "
        f"ON CONFLICT(record_id) DO UPDATE SET {updates}, last_seen=excluded.last_seen"
    )
    inserted = merged = 0
    with connect(db_path) as conn:
        for rec in records:
            row = {c: rec.get(c) for c in DB_COLUMNS}
            exists = conn.execute("SELECT 1 FROM auctions WHERE record_id=?", (row["record_id"],)).fetchone()
            conn.execute(sql, {**row, "now": now})
            if exists:
                merged += 1
            else:
                inserted += 1
    return inserted, merged


def delete_sample_records(db_path: Path | str = DB_PATH) -> int:
    with connect(db_path) as conn:
        return conn.execute("DELETE FROM auctions WHERE is_sample=1").rowcount


def load_dataframe(db_path: Path | str = DB_PATH) -> pd.DataFrame:
    """Load everything as a typed DataFrame (missing values stay NaN / NaT)."""
    with connect(db_path) as conn:
        df = pd.read_sql_query("SELECT * FROM auctions", conn)
    if df.empty:
        return df
    df["auction_datetime"] = pd.to_datetime(df["auction_datetime"], format="ISO8601", errors="coerce")
    for col in ("estimate_low", "estimate_high", "height_cm", "width_cm", "depth_cm", "insured_value"):
        df[col] = pd.to_numeric(df[col], errors="coerce")
    df["is_sample"] = df["is_sample"].fillna(0).astype(bool)
    # Midpoint only when BOTH ends of the estimate are known.
    df["estimate_mid"] = (df["estimate_low"] + df["estimate_high"]) / 2
    # Longest of the sides that are known (NaN if none are known).
    df["longest_side_cm"] = df[["height_cm", "width_cm", "depth_cm"]].max(axis=1)
    return df


# --------------------------------------------------------------------------- #
# High-level jobs
# --------------------------------------------------------------------------- #
def run_collection(config_path: Path | str = CONFIG_PATH, db_path: Path | str = DB_PATH) -> dict:
    cfg = load_config(config_path)
    records = scrape_site(cfg)
    inserted, merged = upsert_records(records, db_path)
    summary = {"found": len(records), "inserted": inserted, "duplicates_merged": merged,
               "finished": datetime.now().strftime("%Y-%m-%d %H:%M:%S")}
    log.info("Run complete: %s", summary)
    return summary


def load_sample_data(config_path: Path | str = CONFIG_PATH, db_path: Path | str = DB_PATH) -> dict:
    """Load the bundled, fictional SAMPLE data (clearly flagged is_sample=1)."""
    cfg = load_config(config_path)
    sample_path = BASE_DIR / cfg.get("sample_html", "sample_data/sample_auction_page.html")
    records = scrape_html_file(sample_path, cfg, is_sample=True)
    inserted, merged = upsert_records(records, db_path)
    return {"found": len(records), "inserted": inserted, "duplicates_merged": merged}


class BackgroundScheduler:
    """Runs a job now and then every `interval_minutes` in a background thread."""

    def __init__(self, interval_minutes: float, job: Callable[[], dict]):
        self.interval = max(1.0, float(interval_minutes)) * 60
        self.job = job
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self.last_status = "Not run yet"

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                result = self.job()
                self.last_status = f"OK at {result.get('finished')}: {result}"
            except ScraperError as exc:
                self.last_status = f"Stopped at {datetime.now():%Y-%m-%d %H:%M:%S}: {exc}"
                log.error("Scheduled run stopped: %s", exc)
            except Exception as exc:  # keep the scheduler alive
                self.last_status = f"Error at {datetime.now():%Y-%m-%d %H:%M:%S}: {exc}"
                log.exception("Scheduled run failed")
            self._stop.wait(self.interval)

    def start(self) -> None:
        if not self.running:
            self._stop.clear()
            self._thread = threading.Thread(target=self._loop, daemon=True, name="auction-scheduler")
            self._thread.start()

    def stop(self) -> None:
        self._stop.set()


# --------------------------------------------------------------------------- #
# Command line
# --------------------------------------------------------------------------- #
def setup_logging() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        handlers=[logging.StreamHandler(), logging.FileHandler(DATA_DIR / "scraper.log", encoding="utf-8")],
    )


def main(argv: Optional[list[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Auction data collector")
    ap.add_argument("--config", default=str(CONFIG_PATH), help="path to config.json")
    group = ap.add_mutually_exclusive_group()
    group.add_argument("--once", action="store_true", help="run one collection (default)")
    group.add_argument("--schedule", type=float, metavar="MINUTES", help="repeat every N minutes")
    group.add_argument("--sample", action="store_true", help="load SAMPLE data for testing")
    group.add_argument("--clear-sample", action="store_true", help="delete SAMPLE rows")
    group.add_argument("--html-file", metavar="PATH", help="parse a saved HTML page instead of fetching")
    args = ap.parse_args(argv)
    setup_logging()

    try:
        if args.sample:
            print("Loaded SAMPLE data:", load_sample_data(args.config))
        elif args.clear_sample:
            print(f"Removed {delete_sample_records()} sample rows")
        elif args.html_file:
            cfg = load_config(args.config)
            recs = scrape_html_file(args.html_file, cfg)
            print("Parsed from file:", dict(zip(("inserted", "duplicates_merged"), upsert_records(recs))))
        elif args.schedule:
            sched = BackgroundScheduler(args.schedule, lambda: run_collection(args.config))
            sched.start()
            print(f"Collecting every {args.schedule:g} minutes. Press Ctrl+C to stop.")
            try:
                while sched.running:
                    time.sleep(1)
            except KeyboardInterrupt:
                sched.stop()
                print("\nStopped.")
        else:
            print("Run complete:", run_collection(args.config))
    except AccessBlocked as exc:
        log.error("ACCESS BLOCKED: %s", exc)
        return 2
    except ScraperError as exc:
        log.error("%s", exc)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
