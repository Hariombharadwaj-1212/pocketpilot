import json
import os
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
CONFIG_PATH = ROOT / "static" / "config.js"
SUPABASE_URL = os.environ.get("SUPABASE_URL", "").strip()
SUPABASE_ANON_KEY = os.environ.get("SUPABASE_ANON_KEY", "").strip()

if bool(SUPABASE_URL) != bool(SUPABASE_ANON_KEY):
    raise SystemExit(
        "Set both SUPABASE_URL and SUPABASE_ANON_KEY, or leave both unset."
    )

if SUPABASE_URL and not SUPABASE_URL.startswith("https://"):
    raise SystemExit("SUPABASE_URL must use HTTPS.")

config = {
    "supabaseUrl": SUPABASE_URL,
    "supabaseAnonKey": SUPABASE_ANON_KEY,
}
CONFIG_PATH.write_text(
    "window.POCKETPILOT_CONFIG = "
    + json.dumps(config, separators=(",", ":"))
    + ";\n",
    encoding="utf-8",
)
