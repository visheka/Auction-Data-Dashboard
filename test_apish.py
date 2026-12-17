import apish_api

try:
    result = apish_api.search_auctions("rolex")

    print("API.SH CONNECTION SUCCESSFUL!")
    print("Total auction listings:", result.get("total"))
    print("Listings returned:", len(result.get("lots", [])))

    if result.get("lots"):
        print("\nFirst auction listing:")
        print(result["lots"][0])

except Exception as error:
    print("API ERROR:", error)