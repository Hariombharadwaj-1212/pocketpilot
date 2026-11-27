import json
import os
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
CONFIG_PATH = ROOT / "static" / "config.js"
BACKEND_URL = os.environ.get("BACKEND_URL", "").strip().rstrip("/")

if BACKEND_URL and not BACKEND_URL.startswith("https://"):
    raise SystemExit("BACKEND_URL must use HTTPS.")

config = {"apiBaseUrl": BACKEND_URL}
CONFIG_PATH.write_text(
    "window.POCKETPILOT_CONFIG = "
    + json.dumps(config, separators=(",", ":"))
    + ";\n",
    encoding="utf-8",
)
