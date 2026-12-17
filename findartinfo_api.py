import os
from pathlib import Path

import requests
from dotenv import load_dotenv

# Load the API key from the .env file in this project folder
BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")

API_KEY = os.getenv("FINDARTINFO_API_KEY")
API_BASE = "https://findartinfo.com/api/v1"


def get_headers():
    if not API_KEY:
        raise ValueError(
            "API key not found. Check FINDARTINFO_API_KEY in your .env file."
        )

    return {
        "X-API-Key": API_KEY,
        "Accept": "application/json"
    }


def make_request(endpoint, params=None):
    url = f"{API_BASE}/{endpoint}"

    try:
        response = requests.get(
            url,
            headers=get_headers(),
            params=params,
            timeout=20
        )

        response.raise_for_status()
        return response.json()

    except requests.exceptions.HTTPError as error:
        if response.status_code == 429:
            raise RuntimeError(
                "API rate limit reached. Please wait before trying again."
            ) from error

        raise RuntimeError(
            f"API request failed with status {response.status_code}."
        ) from error

    except requests.exceptions.RequestException as error:
        raise RuntimeError(f"Connection error: {error}") from error


def search_artworks(query, item_type="art", limit=10):
    return make_request(
        "artworks/search",
        {
            "q": query,
            "item_type": item_type,
            "limit": limit
        }
    )


def search_artists(query, limit=10):
    return make_request(
        "artists/search",
        {
            "q": query,
            "limit": limit
        }
    )


def get_usage():
    return make_request("account/usage")