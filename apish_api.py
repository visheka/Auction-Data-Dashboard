import os
from pathlib import Path

import requests
from dotenv import load_dotenv

# Load API key
BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")

API_KEY = os.getenv("APISH_KEY")

API_URL = "https://api.api.sh/liveauctioneers/v1/search"


def search_auctions(query="rolex"):

    if not API_KEY:
        raise ValueError("API.SH key not found in .env file.")

    headers = {
        "x-api-key": API_KEY,
        "Accept": "application/json"
    }

    params = {
        "q": query
    }

    try:
        response = requests.get(
            API_URL,
            headers=headers,
            params=params,
            timeout=30
        )

        response.raise_for_status()

        return response.json()

    except requests.exceptions.RequestException as error:
        raise RuntimeError(
            f"API.SH request failed: {error}"
        ) from error