"""
app.py - Auction Data Dashboard with FindArtInfo and API.SH integration.

Features:
- LiveAuctioneers auction search through API.SH
- Auction image previews
- FindArtInfo artist search
- FindArtInfo artwork search
- Local auction database
- Filters and sorting
- Scheduled collection
- CSV and Excel exports
- Artist chart

Run:
streamlit run app.py
"""

from __future__ import annotations

import io
from datetime import datetime

import pandas as pd
import streamlit as st

import filters as flt
import scraper
import findartinfo_api
import apish_api


# ----------------------------------------------------------------------------- #
# Page configuration
# ----------------------------------------------------------------------------- #

st.set_page_config(
    page_title="Auction Data Dashboard",
    page_icon="🖼️",
    layout="wide"
)

st.title("🖼️ Auction Data Dashboard")


# ----------------------------------------------------------------------------- #
# Temporary session storage
# ----------------------------------------------------------------------------- #

SESSION_DEFAULTS = {
    "findartinfo_artists": [],
    "findartinfo_artworks": [],
    "apish_auctions": [],
    "apish_query": "",
    "apish_total": 0,
}

for key, default in SESSION_DEFAULTS.items():
    if key not in st.session_state:
        st.session_state[key] = default


# ----------------------------------------------------------------------------- #
# API.SH LiveAuctioneers Auction Search
# ----------------------------------------------------------------------------- #

st.header("🔨 LiveAuctioneers Auction Search")

st.write(
    "Search auction listings through the API.SH third-party service. "
    "Results are displayed temporarily and are not saved to the local database."
)

with st.form("apish_search_form"):

    apish_query = st.text_input(
        "Enter auction item or keyword",
        placeholder="Example: Rolex, Painting, Sculpture"
    )

    apish_search_button = st.form_submit_button(
        "Search Live Auctions",
        use_container_width=True
    )


if apish_search_button:

    if not apish_query.strip():

        st.warning("Please enter an auction search keyword.")

    else:

        with st.spinner("Searching auction listings..."):

            try:

                response = apish_api.search_auctions(
                    apish_query.strip()
                )

                if isinstance(response, dict):

                    data = response.get("data", response)

                    if isinstance(data, dict):

                        lots = data.get("lots", [])

                        st.session_state["apish_total"] = data.get(
                            "total",
                            len(lots)
                        )

                    else:

                        lots = []

                    if isinstance(lots, list):

                        st.session_state["apish_auctions"] = lots
                        st.session_state["apish_query"] = (
                            apish_query.strip()
                        )

                        if not lots:
                            st.info("No auction listings found.")

                    else:

                        st.error(
                            "Unexpected auction data format."
                        )

                else:

                    st.error("Unexpected API.SH response.")

            except Exception as error:

                st.error(f"API.SH error: {error}")


# ----------------------------------------------------------------------------- #
# Display API.SH auction results
# ----------------------------------------------------------------------------- #

apish_results = st.session_state["apish_auctions"]

if apish_results:

    st.subheader(
        "Auction Results: "
        + st.session_state["apish_query"]
    )

    a1, a2 = st.columns(2)

    a1.metric(
        "Total matching auction listings",
        st.session_state["apish_total"]
    )

    a2.metric(
        "Listings returned",
        len(apish_results)
    )

    auction_rows = []

    for lot in apish_results:

        auction_house = lot.get("auction_house") or {}
        location = lot.get("location") or {}

        auction_rows.append({

            "Title": lot.get("title"),
            "Lot Number": lot.get("lot_number"),
            "Auction House": auction_house.get("name"),
            "City": location.get("city"),
            "Country": location.get("country"),
            "Currency": lot.get("currency"),
            "Estimate Low": lot.get("estimate_low"),
            "Estimate High": lot.get("estimate_high"),
            "Current Bid": lot.get("current_bid"),
            "Sold Price": lot.get("sold_price"),
            "Status": lot.get("status"),
            "Sale Start": lot.get("sale_start"),
            "Listing URL": lot.get("url")

        })

    auction_df = pd.DataFrame(auction_rows)

    st.subheader("📋 Auction Listing Details")

    st.dataframe(
        auction_df,
        use_container_width=True,
        hide_index=True,
        column_config={

            "Estimate Low": st.column_config.NumberColumn(
                format="%,.2f"
            ),

            "Estimate High": st.column_config.NumberColumn(
                format="%,.2f"
            ),

            "Current Bid": st.column_config.NumberColumn(
                format="%,.2f"
            ),

            "Sold Price": st.column_config.NumberColumn(
                format="%,.2f"
            ),

            "Listing URL": st.column_config.LinkColumn(
                display_text="Open Auction"
            )

        }
    )

    # ------------------------------------------------------------------------- #
    # Auction Image Gallery
    # ------------------------------------------------------------------------- #

    st.divider()

    st.subheader("🖼️ Auction Image Gallery")

    st.write(
        "Preview images provided in the auction listing response."
    )

    for index, lot in enumerate(apish_results):

        images = lot.get("images") or []

        if isinstance(images, str):
            images = [images]

        if not isinstance(images, list):
            images = []

        if not images:
            continue

        with st.expander(
            f"{lot.get('title', 'Auction Item')} - "
            f"Lot {lot.get('lot_number', 'N/A')}"
        ):

            st.write(
                f"**Auction House:** "
                f"{(lot.get('auction_house') or {}).get('name', 'N/A')}"
            )

            st.write(
                f"**Currency:** {lot.get('currency', 'N/A')}"
            )

            st.write(
                f"**Current Bid:** "
                f"{lot.get('current_bid', 'N/A')}"
            )

            valid_images = [
                url for url in images
                if isinstance(url, str)
                and url.startswith("https://")
            ]

            if valid_images:

                image_columns = st.columns(3)

                for image_index, image_url in enumerate(
                    valid_images[:6]
                ):

                    with image_columns[image_index % 3]:

                        st.image(
                            image_url,
                            caption=(
                                f"Image {image_index + 1}"
                            ),
                            use_container_width=True
                        )

            else:

                st.info("No valid image URLs available.")

            listing_url = lot.get("url")

            if (
                isinstance(listing_url, str)
                and listing_url.startswith("https://")
            ):

                st.link_button(
                    "Open Original Auction Listing",
                    listing_url
                )

    st.caption(
        "Data provided through API.SH, a third-party service. "
        "Auction images and catalogue content belong to their "
        "respective rights holders. Use is subject to applicable "
        "provider and source-site terms."
    )

    if st.button("Clear LiveAuctioneers Results"):

        st.session_state["apish_auctions"] = []
        st.session_state["apish_query"] = ""
        st.session_state["apish_total"] = 0

        st.rerun()


st.divider()


# ----------------------------------------------------------------------------- #
# FindArtInfo Artist Search
# ----------------------------------------------------------------------------- #

st.header("🎨 FindArtInfo Artist Search")

st.write(
    "Search artist information using the FindArtInfo API. "
    "Results are displayed temporarily and are not saved to the local database."
)

with st.form("artist_search_form"):

    artist_query = st.text_input(
        "Enter artist name",
        placeholder="Example: Pablo Picasso"
    )

    artist_search_button = st.form_submit_button(
        "Search Artist",
        use_container_width=True
    )


if artist_search_button:

    if not artist_query.strip():

        st.warning("Please enter an artist name.")

    else:

        with st.spinner("Searching for artists..."):

            try:

                response = findartinfo_api.search_artists(
                    artist_query.strip(),
                    limit=5
                )

                if response.get("success"):

                    data = response.get("data", {})
                    artists = data.get("artists", [])

                    st.session_state["findartinfo_artists"] = artists
                    st.session_state["findartinfo_query"] = artist_query.strip()

                    if not artists:
                        st.info("No artists found.")

                else:

                    st.error("Artist search was unsuccessful.")

            except Exception as error:

                st.error(f"FindArtInfo API error: {error}")


artists_found = st.session_state["findartinfo_artists"]

if artists_found:

    st.subheader(
        f"Artist Results: {st.session_state.get('findartinfo_query', '')}"
    )

    artist_rows = []

    for artist in artists_found:

        statistics = artist.get("statistics") or {}

        artist_rows.append({

            "Artist": artist.get("name"),
            "Nationality": artist.get("nationalityName"),
            "Birth Year": artist.get("birthYear"),
            "Death Year": artist.get("deathYear"),
            "Total Auction Lots": statistics.get("totalLots"),
            "Lots Sold": statistics.get("totalSold"),
            "Average Price (USD)": statistics.get("avgPriceUsd"),
            "Highest Price (USD)": statistics.get("highestPriceUsd"),
            "Price Restricted": statistics.get("priceGated")

        })

    st.dataframe(
        pd.DataFrame(artist_rows),
        use_container_width=True,
        hide_index=True
    )

    st.caption(
        "Source: FindArtInfo.com — https://findartinfo.com"
    )

    if st.button("Clear Artist Results"):

        st.session_state["findartinfo_artists"] = []

        if "findartinfo_query" in st.session_state:
            del st.session_state["findartinfo_query"]

        st.rerun()


st.divider()


# ----------------------------------------------------------------------------- #
# FindArtInfo Artwork Search
# ----------------------------------------------------------------------------- #

st.header("🖼️ FindArtInfo Artwork Search")

st.write(
    "Search auction artwork records using the FindArtInfo API."
)

with st.form("artwork_search_form"):

    artwork_query = st.text_input(
        "Enter artwork or artist name",
        placeholder="Example: Pablo Picasso"
    )

    item_type = st.selectbox(
        "Artwork category",
        [
            "art",
            "antique",
            "luxury",
            "wine",
            "collectible"
        ]
    )

    artwork_search_button = st.form_submit_button(
        "Search Artworks",
        use_container_width=True
    )


if artwork_search_button:

    if not artwork_query.strip():

        st.warning("Please enter an artwork or artist name.")

    else:

        with st.spinner("Searching auction artworks..."):

            try:

                response = findartinfo_api.search_artworks(
                    artwork_query.strip(),
                    item_type=item_type,
                    limit=10
                )

                if response.get("success"):

                    data = response.get("data", {})

                    if isinstance(data, dict):
                        artworks = data.get("artworks", [])

                    elif isinstance(data, list):
                        artworks = data

                    else:
                        artworks = []

                    st.session_state["findartinfo_artworks"] = artworks

                    st.session_state["findartinfo_artwork_query"] = (
                        artwork_query.strip()
                    )

                    if not artworks:
                        st.info("No artwork records found.")

                else:

                    st.error("Artwork search was unsuccessful.")

            except Exception as error:

                st.error(f"FindArtInfo API error: {error}")


artwork_results = st.session_state["findartinfo_artworks"]

if artwork_results:

    st.subheader(
        "Artwork Results: "
        + st.session_state.get("findartinfo_artwork_query", "")
    )

    if isinstance(artwork_results, list):

        if all(isinstance(item, dict) for item in artwork_results):

            st.dataframe(
                pd.json_normalize(artwork_results),
                use_container_width=True,
                hide_index=True
            )

        else:

            st.json(artwork_results)

    else:

        st.json(artwork_results)

    st.caption(
        "Source: FindArtInfo.com — https://findartinfo.com. "
        "Auction photographs and catalogue content belong to their "
        "respective rights holders."
    )

    if st.button("Clear Artwork Results"):

        st.session_state["findartinfo_artworks"] = []

        if "findartinfo_artwork_query" in st.session_state:
            del st.session_state["findartinfo_artwork_query"]

        st.rerun()


st.divider()


# ----------------------------------------------------------------------------- #
# Background scheduler
# ----------------------------------------------------------------------------- #

@st.cache_resource
def scheduler_holder():

    return {
        "scheduler": None,
        "interval": None
    }


def set_auto_collection(enabled: bool, minutes: int):

    holder = scheduler_holder()
    current = holder["scheduler"]

    if enabled:

        if (
            current is None
            or not current.running
            or holder["interval"] != minutes
        ):

            if current is not None:
                current.stop()

            holder["scheduler"] = scraper.BackgroundScheduler(
                minutes,
                scraper.run_collection
            )

            holder["interval"] = minutes

            holder["scheduler"].start()

    elif current is not None:

        current.stop()
        holder["scheduler"] = None


# ----------------------------------------------------------------------------- #
# Sidebar - Data Collection
# ----------------------------------------------------------------------------- #

with st.sidebar:

    st.header("1. Data")

    if st.button(
        "Collect from website now",
        use_container_width=True
    ):

        with st.spinner("Collecting auction data..."):

            try:

                st.success(
                    f"Done: {scraper.run_collection()}"
                )

            except scraper.AccessBlocked as error:

                st.error(
                    f"Access blocked - stopped on purpose.\n\n{error}"
                )

            except scraper.ScraperError as error:

                st.error(str(error))

            except Exception as error:

                st.error(f"Unexpected error: {error}")


    c1, c2 = st.columns(2)

    if c1.button(
        "Load SAMPLE data",
        use_container_width=True
    ):

        st.success(
            f"Sample data loaded: {scraper.load_sample_data()}"
        )

    if c2.button(
        "Remove SAMPLE",
        use_container_width=True
    ):

        st.info(
            f"Removed {scraper.delete_sample_records()} sample rows"
        )


    st.subheader("Scheduled collection")

    holder = scheduler_holder()

    auto_on = st.toggle(
        "Auto-collect while this app is running",
        value=bool(
            holder["scheduler"]
            and holder["scheduler"].running
        )
    )

    minutes = st.number_input(
        "Every N minutes",
        min_value=5,
        max_value=1440,
        value=int(holder["interval"] or 60),
        step=5
    )

    set_auto_collection(
        auto_on,
        int(minutes)
    )

    if holder["scheduler"] is not None:

        st.caption(
            f"Last run: {holder['scheduler'].last_status}"
        )


# ----------------------------------------------------------------------------- #
# Load Local Auction Database
# ----------------------------------------------------------------------------- #

df = scraper.load_dataframe()

if df.empty:

    st.info(
        "No local auction data is available yet.\n\n"
        "1. Click Load SAMPLE data in the sidebar to test the dashboard.\n"
        "2. Configure config.json before collecting website data.\n"
        "3. FindArtInfo and API.SH searches are available above."
    )

    st.stop()


if df["is_sample"].any():

    st.warning(
        "⚠️ The dataset includes SAMPLE data (fictional, for testing only). "
        "Use Remove SAMPLE before relying on any numbers."
    )


# ----------------------------------------------------------------------------- #
# Sidebar - Filters
# ----------------------------------------------------------------------------- #

with st.sidebar:

    st.header("2. Filters")

    st.caption(
        "All active filters are combined (AND)."
    )

    include_sample = (
        st.checkbox(
            "Include SAMPLE rows",
            value=True
        )
        if df["is_sample"].any()
        else True
    )

    dates = df["auction_datetime"].dropna()

    date_range = ()

    if not dates.empty:

        date_range = st.date_input(
            "Auction date range",
            value=(),
            min_value=dates.min().date(),
            max_value=dates.max().date()
        )

    date_start = (
        date_range[0]
        if len(date_range) >= 1
        else None
    )

    date_end = (
        date_range[1]
        if len(date_range) == 2
        else None
    )


    artists = st.multiselect(
        "Artist (pick)",
        sorted(
            df["artist"].dropna().unique(),
            key=str.casefold
        )
    )

    artist_contains = st.text_input(
        "Artist name contains"
    )


    currencies = st.multiselect(
        "Currency",
        sorted(df["currency"].dropna().unique()),
        help="No currency conversion is performed."
    )


    st.markdown("**Value / estimate**")

    basis_label = st.selectbox(
        "Compare using",
        list(flt.VALUE_BASIS_OPTIONS)
    )

    v1, v2 = st.columns(2)

    value_min = v1.number_input(
        "Min",
        min_value=0.0,
        value=None,
        step=100.0,
        key="vmin"
    )

    value_max = v2.number_input(
        "Max",
        min_value=0.0,
        value=None,
        step=100.0,
        key="vmax"
    )


    st.markdown("**Size - longest side (cm)**")

    s1, s2 = st.columns(2)

    size_min = s1.number_input(
        "Min",
        min_value=0.0,
        value=None,
        step=5.0,
        key="smin"
    )

    size_max = s2.number_input(
        "Max",
        min_value=0.0,
        value=None,
        step=5.0,
        key="smax"
    )


    st.markdown("**Insured value**")

    i1, i2 = st.columns(2)

    ins_min = i1.number_input(
        "Min",
        min_value=0.0,
        value=None,
        step=100.0,
        key="imin"
    )

    ins_max = i2.number_input(
        "Max",
        min_value=0.0,
        value=None,
        step=100.0,
        key="imax"
    )


    include_missing = st.checkbox(
        "Keep listings with missing values",
        value=False,
        help="Missing values are never treated as zero."
    )


# ----------------------------------------------------------------------------- #
# Filter Criteria
# ----------------------------------------------------------------------------- #

criteria = flt.FilterCriteria(

    date_start=date_start,
    date_end=date_end,

    artists=artists,
    artist_contains=artist_contains,

    currencies=currencies,

    value_basis=flt.VALUE_BASIS_OPTIONS[basis_label],

    value_min=value_min,
    value_max=value_max,

    size_min=size_min,
    size_max=size_max,

    insured_min=ins_min,
    insured_max=ins_max,

    include_missing=include_missing,
    include_sample=include_sample
)


# ----------------------------------------------------------------------------- #
# Main - Search and Sort
# ----------------------------------------------------------------------------- #

top1, top2, top3 = st.columns([3, 2, 1])

criteria.search = top1.text_input(
    "🔍 Search (artist, title, lot, sizes, notes...)",
    placeholder="e.g. blue harbour"
)

sort_label = top2.selectbox(
    "Sort by",
    list(flt.SORT_OPTIONS)
)

ascending = (
    top3.radio(
        "Order",
        ["Ascending", "Descending"],
        horizontal=False
    ) == "Ascending"
)


result = flt.sort_dataframe(
    flt.apply_filters(df, criteria),
    sort_label,
    ascending
)


# ----------------------------------------------------------------------------- #
# Dashboard Metrics
# ----------------------------------------------------------------------------- #

m1, m2, m3, m4 = st.columns(4)

m1.metric(
    "Matching listings",
    len(result),
    delta=f"of {len(df)} total",
    delta_color="off"
)

m2.metric(
    "Active filters",
    flt.active_filter_count(criteria)
)

m3.metric(
    "Missing insured value",
    int(result["insured_value"].isna().sum())
    if len(result)
    else 0
)


upcoming = (
    result["auction_datetime"] >= pd.Timestamp(datetime.now())
    if len(result)
    else pd.Series(dtype=bool)
)

m4.metric(
    "Upcoming auctions",
    int(upcoming.sum())
    if len(result)
    else 0
)


# ----------------------------------------------------------------------------- #
# Currency Warning
# ----------------------------------------------------------------------------- #

if (
    len(result)
    and result["currency"].nunique() > 1
    and (
        criteria.value_min is not None
        or criteria.value_max is not None
        or criteria.insured_min is not None
        or criteria.insured_max is not None
    )
):

    st.info(
        "Results contain more than one currency. "
        "Values are NOT converted. Use the Currency filter."
    )


# ----------------------------------------------------------------------------- #
# Display Auction Table
# ----------------------------------------------------------------------------- #

if result.empty:

    st.warning(
        "No listings match the current filters. "
        "Clear the search field or adjust your filters."
    )

    st.stop()


table = result.copy()

st.dataframe(
    table,
    use_container_width=True,
    hide_index=True,
    column_config={

        "Auction date/time": st.column_config.DatetimeColumn(
            format="YYYY-MM-DD HH:mm"
        ),

        "Estimate low": st.column_config.NumberColumn(
            format="%,.0f"
        ),

        "Estimate high": st.column_config.NumberColumn(
            format="%,.0f"
        ),

        "Insured value": st.column_config.NumberColumn(
            format="%,.0f"
        ),

        "Link": st.column_config.LinkColumn(
            display_text="Open"
        )

    }
)

st.caption(
    "Blank cells mean the site did not provide that value. "
    "Dimensions assume height × width × depth."
)


# ----------------------------------------------------------------------------- #
# Export Filtered Results
# ----------------------------------------------------------------------------- #

csv_bytes = table.to_csv(
    index=False
).encode("utf-8-sig")

xlsx_buffer = io.BytesIO()

with pd.ExcelWriter(
    xlsx_buffer,
    engine="openpyxl"
) as writer:

    table.to_excel(
        writer,
        index=False,
        sheet_name="Auctions"
    )


stamp = datetime.now().strftime(
    "%Y%m%d_%H%M"
)

d1, d2, _ = st.columns([1, 1, 4])

d1.download_button(
    "⬇️ Download CSV",
    csv_bytes,
    f"auctions_{stamp}.csv",
    "text/csv"
)

d2.download_button(
    "⬇️ Download Excel",
    xlsx_buffer.getvalue(),
    f"auctions_{stamp}.xlsx",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
)


# ----------------------------------------------------------------------------- #
# Artist Chart
# ----------------------------------------------------------------------------- #

with st.expander("Listings per artist (filtered)"):

    st.bar_chart(
        result["artist"]
        .fillna("(no artist listed)")
        .value_counts()
    )
