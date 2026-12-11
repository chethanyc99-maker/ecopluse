
import os
import requests
from dotenv import load_dotenv

load_dotenv()

api_key = os.getenv("NASA_FIRMS_MAP_KEY")

if not api_key:
    raise SystemExit("ERROR: NASA_FIRMS_MAP_KEY is missing.")

url = "https://firms.modaps.eosdis.nasa.gov/mapserver/mapkey_status/"

try:
    response = requests.get(
        url,
        params={"MAP_KEY": api_key},
        timeout=20
    )
    response.raise_for_status()
    data = response.json()

    if "transaction_limit" not in data:
        raise ValueError("Unexpected response. Check the API key.")

    print("SUCCESS: NASA FIRMS key is accepted.")
    print("Transaction limit:", data["transaction_limit"])
    print("Transactions used:", data["current_transactions"])
    print("Interval:", data["transaction_interval"])

except Exception as error:
    print("NASA FIRMS connection test failed:", error)
