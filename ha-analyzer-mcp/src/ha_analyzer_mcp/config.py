import os

from dotenv import load_dotenv

load_dotenv()

API_URL = os.environ.get("HA_ANALYZER_API_URL", "").rstrip("/")
API_TOKEN = os.environ.get("HA_ANALYZER_API_TOKEN", "")
