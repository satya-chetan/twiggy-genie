"""All settings in one place. Secrets come from .env, never from the code."""
import os

from dotenv import load_dotenv

load_dotenv()

DATABASE_URL = os.environ.get("DATABASE_URL", "")
PORT = int(os.environ.get("PORT", "8000"))
# Render sets RENDER_EXTERNAL_URL for us. On a laptop we fall back to localhost.
PUBLIC_URL = os.environ.get("RENDER_EXTERNAL_URL", f"http://127.0.0.1:{PORT}")

LLM_API_KEY = os.environ.get("LLM_API_KEY") or os.environ.get("GEMINI_API_KEY", "")
LLM_BASE_URL = os.environ.get(
    "LLM_BASE_URL", "https://generativelanguage.googleapis.com/v1beta/openai"
).rstrip("/")
LLM_MODEL = os.environ.get("LLM_MODEL", "gemini-3.8-flash")
# Used when LLM_MODEL is overloaded or too slow. Empty = no fallback (the default for other providers).
LLM_FALLBACK_MODEL = os.environ.get(
    "LLM_FALLBACK_MODEL", "gemini-3.5-flash-lite" if "generativelanguage.googleapis.com" in LLM_BASE_URL else "")
LLM_TIMEOUT = 30                 # seconds to wait for one AI answer
LLM_COOLDOWN = 120               # seconds to stay on the fallback after LLM_MODEL fails

DEFAULT_BUDGET = 500
HIGH_VALUE_LIMIT = 2000          # above this we ask a second time
CONFIRMATION_MINUTES = 10
TOKEN_DAYS = 30
MAX_QUANTITY = 20
MINUTES_PER_KM = 3               # a rider averaging 20 km/h in city traffic

# Seconds after placing an order at which each status begins (demo speed).
ORDER_TIMELINE = [
    ("PLACED", 0),
    ("ACCEPTED", 20),
    ("PREPARING", 60),
    ("OUT_FOR_DELIVERY", 120),
    ("DELIVERED", 240),
]

# Used as the delivery point: the average position of each city's restaurants.
CITY_CENTRES = {
    "Bengaluru": (12.9680, 77.5871),
    "Mumbai": (19.0590, 72.8782),
    "Delhi": (28.6225, 77.2146),
    "Hyderabad": (17.3892, 78.4804),
    "Pune": (18.5116, 73.8745),
    "Chennai": (13.0689, 80.2747),
}
