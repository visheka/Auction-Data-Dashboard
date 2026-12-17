from findartinfo_api import search_artists

try:
    result = search_artists("Picasso", limit=5)

    print("Artist search successful!")
    print(result)

except Exception as error:
    print("API Error:", error)