"""
filters.py - Combine any number of filters, plus search and sorting.

All filters are ANDed together. Listings with a missing value for an active filter
are excluded by default (we never assume a value); set include_missing=True to keep them.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Optional

import pandas as pd

VALUE_BASIS_OPTIONS = {
    "Estimate - low": "estimate_low",
    "Estimate - high": "estimate_high",
    "Estimate - midpoint (needs both ends)": "estimate_mid",
}

SORT_OPTIONS = {
    "Auction date": "auction_datetime",
    "Artist": "artist",
    "Estimate (low)": "estimate_low",
    "Estimate (high)": "estimate_high",
    "Insured value": "insured_value",
    "Longest side (cm)": "longest_side_cm",
}

SEARCH_COLUMNS = ["artist", "title", "lot_number", "estimate_text", "size_text",
                  "insured_text", "source"]


@dataclass
class FilterCriteria:
    search: str = ""
    date_start: Optional[date] = None
    date_end: Optional[date] = None
    artists: list[str] = field(default_factory=list)       # exact (case-insensitive) picks
    artist_contains: str = ""                               # partial name
    currencies: list[str] = field(default_factory=list)
    value_basis: str = "estimate_low"
    value_min: Optional[float] = None
    value_max: Optional[float] = None
    size_min: Optional[float] = None                        # longest side, cm
    size_max: Optional[float] = None
    insured_min: Optional[float] = None
    insured_max: Optional[float] = None
    include_missing: bool = False
    include_sample: bool = True


def _range_mask(series: pd.Series, lo: Optional[float], hi: Optional[float]) -> pd.Series:
    mask = pd.Series(True, index=series.index)
    if lo is not None:
        mask &= series >= lo
    if hi is not None:
        mask &= series <= hi
    return mask


def _keep_missing(mask: pd.Series, series: pd.Series, include_missing: bool) -> pd.Series:
    return (mask | series.isna()) if include_missing else mask


def active_filter_count(c: FilterCriteria) -> int:
    checks = [
        c.date_start or c.date_end,
        c.artists, c.artist_contains.strip(), c.currencies,
        c.value_min is not None or c.value_max is not None,
        c.size_min is not None or c.size_max is not None,
        c.insured_min is not None or c.insured_max is not None,
        c.search.strip(),
    ]
    return sum(1 for item in checks if item)


def apply_filters(df: pd.DataFrame, c: FilterCriteria) -> pd.DataFrame:
    """Return the rows of df that satisfy every active filter."""
    if df.empty:
        return df
    mask = pd.Series(True, index=df.index)

    if not c.include_sample and "is_sample" in df:
        mask &= ~df["is_sample"].astype(bool)

    # Time
    if c.date_start or c.date_end:
        s = df["auction_datetime"]
        m = pd.Series(True, index=df.index)
        if c.date_start:
            m &= s >= pd.Timestamp(c.date_start)
        if c.date_end:
            m &= s < pd.Timestamp(c.date_end) + pd.Timedelta(days=1)
        mask &= _keep_missing(m, s, c.include_missing)

    # Artist (exact picks and/or partial text)
    if c.artists:
        wanted = {a.casefold() for a in c.artists}
        m = df["artist"].astype("object").map(lambda v: isinstance(v, str) and v.casefold() in wanted)
        mask &= _keep_missing(m.astype(bool), df["artist"], c.include_missing)
    if c.artist_contains.strip():
        m = df["artist"].astype("object").map(
            lambda v: isinstance(v, str) and c.artist_contains.strip().casefold() in v.casefold())
        mask &= _keep_missing(m.astype(bool), df["artist"], c.include_missing)

    # Currency (no conversion is ever done)
    if c.currencies:
        m = df["currency"].isin(c.currencies)
        mask &= _keep_missing(m, df["currency"], c.include_missing)

    # Value / estimate
    if c.value_min is not None or c.value_max is not None:
        s = df[c.value_basis]
        mask &= _keep_missing(_range_mask(s, c.value_min, c.value_max), s, c.include_missing)

    # Size (longest known side, cm)
    if c.size_min is not None or c.size_max is not None:
        s = df["longest_side_cm"]
        mask &= _keep_missing(_range_mask(s, c.size_min, c.size_max), s, c.include_missing)

    # Insured value
    if c.insured_min is not None or c.insured_max is not None:
        s = df["insured_value"]
        mask &= _keep_missing(_range_mask(s, c.insured_min, c.insured_max), s, c.include_missing)

    result = df[mask]

    # Free-text search: every word must appear somewhere in the searchable columns.
    terms = c.search.casefold().split()
    if terms and not result.empty:
        cols = [col for col in SEARCH_COLUMNS if col in result.columns]
        haystack = (result[cols].astype("object").fillna("").astype(str)
                    .agg(" ".join, axis=1).str.casefold())
        keep = pd.Series(True, index=result.index)
        for term in terms:
            keep &= haystack.str.contains(term, regex=False)
        result = result[keep]
    return result


def sort_dataframe(df: pd.DataFrame, label: str, ascending: bool = True) -> pd.DataFrame:
    """Sort by a SORT_OPTIONS label; rows with missing values always go last."""
    col = SORT_OPTIONS.get(label)
    if df.empty or col is None or col not in df:
        return df
    if col == "artist":
        key = df[col].astype("object").map(lambda v: v.casefold() if isinstance(v, str) else None)
        return df.assign(_k=key).sort_values("_k", ascending=ascending, na_position="last").drop(columns="_k")
    return df.sort_values(col, ascending=ascending, na_position="last")
