import json
import logging
import os
import sqlite3
from datetime import date
from decimal import Decimal, InvalidOperation
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


ROOT = Path(__file__).resolve().parent
DATABASE = ROOT / "data" / "pocketpilot.sqlite3"
STATIC = ROOT / "static"
CATEGORIES = {
    "Food",
    "Travel",
    "College",
    "Shopping",
    "Recharge",
    "Entertainment",
    "Other",
}
MAX_REQUEST_BYTES = 16_384


def connect():
    connection = sqlite3.connect(DATABASE)
    connection.row_factory = sqlite3.Row
    return connection


def initialize_database():
    DATABASE.parent.mkdir(parents=True, exist_ok=True)
    with connect() as connection:
        connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS settings (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                budget_paise INTEGER NOT NULL CHECK (budget_paise >= 0),
                goal_paise INTEGER NOT NULL CHECK (goal_paise >= 0)
            );
            CREATE TABLE IF NOT EXISTS transactions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL CHECK (length(title) BETWEEN 1 AND 45),
                amount_paise INTEGER NOT NULL CHECK (amount_paise > 0),
                category TEXT NOT NULL,
                spent_date TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS savings_contributions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                amount_paise INTEGER NOT NULL CHECK (amount_paise > 0),
                contributed_date TEXT NOT NULL
            );
            INSERT OR IGNORE INTO settings (id, budget_paise, goal_paise)
            VALUES (1, 800000, 200000);
            """
        )


def to_paise(value, field, allow_zero):
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        raise ValueError(f"{field} must be a valid amount.")
    try:
        amount = Decimal(str(value))
    except InvalidOperation as error:
        raise ValueError(f"{field} must be a valid amount.") from error
    if not amount.is_finite() or amount < 0 or (not allow_zero and amount == 0):
        requirement = "zero or greater" if allow_zero else "greater than zero"
        raise ValueError(f"{field} must be {requirement}.")
    paise = amount * 100
    if paise != paise.to_integral_value():
        raise ValueError(f"{field} can have at most two decimal places.")
    if paise > 9_223_372_036_854_775_807:
        raise ValueError(f"{field} is too large.")
    return int(paise)


def get_state():
    with connect() as connection:
        settings = connection.execute(
            "SELECT budget_paise, goal_paise FROM settings WHERE id = 1"
        ).fetchone()
        transactions = connection.execute(
            """
            SELECT id, title, amount_paise, category, spent_date
            FROM transactions
            ORDER BY spent_date DESC, id DESC
            """
        ).fetchall()
        contributions = connection.execute(
            """
            SELECT id, amount_paise, contributed_date
            FROM savings_contributions
            ORDER BY contributed_date DESC, id DESC
            """
        ).fetchall()
    return {
        "budget": settings["budget_paise"] / 100,
        "goal": settings["goal_paise"] / 100,
        "transactions": [
            {
                "id": row["id"],
                "title": row["title"],
                "amount": row["amount_paise"] / 100,
                "category": row["category"],
                "date": row["spent_date"],
            }
            for row in transactions
        ],
        "contributions": [
            {
                "id": row["id"],
                "amount": row["amount_paise"] / 100,
                "date": row["contributed_date"],
            }
            for row in contributions
        ],
    }


class PocketPilotHandler(BaseHTTPRequestHandler):
    server_version = "PocketPilot/1.0"

    def send_json(self, status, payload):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def read_json(self):
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError as error:
            raise ValueError("Invalid request body.") from error
        if length <= 0 or length > MAX_REQUEST_BYTES:
            raise ValueError("Request body is missing or too large.")
        try:
            payload = json.loads(self.rfile.read(length))
        except (json.JSONDecodeError, UnicodeDecodeError) as error:
            raise ValueError("Request body must be valid JSON.") from error
        if not isinstance(payload, dict):
            raise ValueError("Request body must be a JSON object.")
        return payload

    def do_GET(self):
        if self.path == "/config.js":
            config_path = STATIC / "config.js"
            try:
                body = config_path.read_bytes()
            except FileNotFoundError:
                body = b"window.POCKETPILOT_CONFIG = {};\n"
            except OSError:
                logging.exception("Could not read frontend configuration")
                self.send_error(500, "Could not read frontend configuration.")
                return
            self.send_response(200)
            self.send_header("Content-Type", "application/javascript; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)
            return
        if self.path == "/api/state":
            try:
                self.send_json(200, get_state())
            except sqlite3.Error:
                logging.exception("Could not read application state")
                self.send_json(500, {"error": "Could not load your data."})
            return
        if self.path in ("/", "/index.html"):
            try:
                body = (STATIC / "index.html").read_bytes()
            except OSError:
                logging.exception("Could not read the app page")
                self.send_error(500, "Could not load the app page.")
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)
            return
        self.send_json(404, {"error": "Not found."})

    def do_PUT(self):
        if self.path != "/api/budget":
            self.send_json(404, {"error": "Not found."})
            return
        try:
            payload = self.read_json()
            budget_paise = to_paise(
                payload.get("budget"), "Monthly allowance", allow_zero=True
            )
            goal_paise = to_paise(
                payload.get("goal"), "Savings goal", allow_zero=True
            )
            with connect() as connection:
                connection.execute(
                    """
                    UPDATE settings
                    SET budget_paise = ?, goal_paise = ?
                    WHERE id = 1
                    """,
                    (budget_paise, goal_paise),
                )
            self.send_json(200, get_state())
        except ValueError as error:
            self.send_json(400, {"error": str(error)})
        except sqlite3.Error:
            logging.exception("Could not save budget")
            self.send_json(500, {"error": "Could not save your budget."})

    def do_POST(self):
        if self.path == "/api/savings":
            self.create_savings_contribution()
            return
        if self.path != "/api/transactions":
            self.send_json(404, {"error": "Not found."})
            return
        self.create_transaction()

    def create_transaction(self):
        try:
            payload = self.read_json()
            title = payload.get("title")
            category = payload.get("category")
            spent_date = payload.get("date")
            if not isinstance(title, str) or not 1 <= len(title.strip()) <= 45:
                raise ValueError("Description must be between 1 and 45 characters.")
            if not isinstance(category, str) or category not in CATEGORIES:
                raise ValueError("Choose a valid category.")
            if not isinstance(spent_date, str):
                raise ValueError("Date must be a valid calendar date.")
            try:
                parsed_date = date.fromisoformat(spent_date)
            except ValueError as error:
                raise ValueError("Date must be a valid calendar date.") from error
            if parsed_date.isoformat() != spent_date:
                raise ValueError("Date must use YYYY-MM-DD format.")
            amount_paise = to_paise(
                payload.get("amount"), "Amount", allow_zero=False
            )
            with connect() as connection:
                connection.execute(
                    """
                    INSERT INTO transactions (title, amount_paise, category, spent_date)
                    VALUES (?, ?, ?, ?)
                    """,
                    (title.strip(), amount_paise, category, spent_date),
                )
            self.send_json(201, get_state())
        except ValueError as error:
            self.send_json(400, {"error": str(error)})
        except sqlite3.Error:
            logging.exception("Could not save transaction")
            self.send_json(500, {"error": "Could not save the expense."})

    def create_savings_contribution(self):
        try:
            payload = self.read_json()
            contributed_date = payload.get("date")
            if not isinstance(contributed_date, str):
                raise ValueError("Date must be a valid calendar date.")
            try:
                parsed_date = date.fromisoformat(contributed_date)
            except ValueError as error:
                raise ValueError("Date must be a valid calendar date.") from error
            if parsed_date.isoformat() != contributed_date:
                raise ValueError("Date must use YYYY-MM-DD format.")
            amount_paise = to_paise(
                payload.get("amount"), "Amount", allow_zero=False
            )
            with connect() as connection:
                connection.execute(
                    """
                    INSERT INTO savings_contributions (amount_paise, contributed_date)
                    VALUES (?, ?)
                    """,
                    (amount_paise, contributed_date),
                )
            self.send_json(201, get_state())
        except ValueError as error:
            self.send_json(400, {"error": str(error)})
        except sqlite3.Error:
            logging.exception("Could not save savings contribution")
            self.send_json(500, {"error": "Could not save the contribution."})

    def log_message(self, format_string, *args):
        logging.info("%s - %s", self.address_string(), format_string % args)


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    initialize_database()
    port = int(os.environ.get("PORT", "8000"))
    server = ThreadingHTTPServer(("127.0.0.1", port), PocketPilotHandler)
    print(f"PocketPilot is running at http://127.0.0.1:{port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping PocketPilot.")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
