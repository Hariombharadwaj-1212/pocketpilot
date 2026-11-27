import hashlib
import hmac
import json
import logging
import os
import re
import secrets
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import psycopg
from psycopg.rows import dict_row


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
SESSION_DAYS = 30
PASSWORD_ITERATIONS = 600_000
EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
TOKEN_PATTERN = re.compile(r"^[A-Za-z0-9_-]{20,128}$")
DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()
FRONTEND_ORIGINS = {
    origin.strip().rstrip("/")
    for origin in os.environ.get("FRONTEND_ORIGIN", "").split(",")
    if origin.strip()
}


def connection():
    if not DATABASE_URL.startswith(("postgres://", "postgresql://")):
        raise RuntimeError("DATABASE_URL must point to a PostgreSQL database.")
    database_url = DATABASE_URL.replace("postgres://", "postgresql://", 1)
    return psycopg.connect(database_url, row_factory=dict_row)


def initialize_database():
    with connection() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                id BIGSERIAL PRIMARY KEY,
                email TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL,
                created_at TIMESTAMPTZ NOT NULL DEFAULT now()
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS sessions (
                token_hash TEXT PRIMARY KEY,
                user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                expires_at TIMESTAMPTZ NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS settings (
                user_id BIGINT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
                budget_paise BIGINT NOT NULL DEFAULT 800000 CHECK (budget_paise >= 0),
                goal_paise BIGINT NOT NULL DEFAULT 200000 CHECK (goal_paise >= 0)
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS transactions (
                id BIGSERIAL PRIMARY KEY,
                user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                title TEXT NOT NULL CHECK (char_length(btrim(title)) BETWEEN 1 AND 45),
                amount_paise BIGINT NOT NULL CHECK (amount_paise > 0),
                category TEXT NOT NULL CHECK (
                    category IN (
                        'Food', 'Travel', 'College', 'Shopping',
                        'Recharge', 'Entertainment', 'Other'
                    )
                ),
                spent_date DATE NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS savings_contributions (
                id BIGSERIAL PRIMARY KEY,
                user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                amount_paise BIGINT NOT NULL CHECK (amount_paise > 0),
                contributed_date DATE NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS transactions_user_date_idx
            ON transactions (user_id, spent_date DESC, id DESC)
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS savings_user_date_idx
            ON savings_contributions (user_id, contributed_date DESC, id DESC)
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
    if amount > Decimal("92233720368547758.07"):
        raise ValueError(f"{field} is too large.")
    try:
        normalized = amount.quantize(Decimal("0.01"))
    except InvalidOperation as error:
        raise ValueError(f"{field} must have at most two decimal places.") from error
    if normalized != amount:
        raise ValueError(f"{field} can have at most two decimal places.")
    return int(normalized * 100)


def password_hash(password):
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt, PASSWORD_ITERATIONS
    )
    return "pbkdf2_sha256${}${}${}".format(
        PASSWORD_ITERATIONS, salt.hex(), digest.hex()
    )


def verify_password(password, encoded):
    try:
        algorithm, iterations, salt_hex, digest_hex = encoded.split("$")
        if algorithm != "pbkdf2_sha256":
            return False
        expected = bytes.fromhex(digest_hex)
        actual = hashlib.pbkdf2_hmac(
            "sha256", password.encode("utf-8"), bytes.fromhex(salt_hex), int(iterations)
        )
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(actual, expected)


def token_digest(token):
    return hashlib.sha256(token.encode("ascii")).hexdigest()


def create_session(conn, user_id):
    token = secrets.token_urlsafe(32)
    expires_at = datetime.now(timezone.utc) + timedelta(days=SESSION_DAYS)
    conn.execute("DELETE FROM sessions WHERE expires_at <= now()")
    conn.execute(
        "INSERT INTO sessions (token_hash, user_id, expires_at) VALUES (%s, %s, %s)",
        (token_digest(token), user_id, expires_at),
    )
    return token


class PocketPilotHandler(BaseHTTPRequestHandler):
    server_version = "PocketPilotAPI/1.0"

    def send_json(self, status, payload):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        origin = self.headers.get("Origin", "").rstrip("/")
        if origin in FRONTEND_ORIGINS:
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Vary", "Origin")
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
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

    def bearer_token(self):
        authorization = self.headers.get("Authorization", "")
        scheme, separator, token = authorization.partition(" ")
        if separator and scheme.lower() == "bearer" and TOKEN_PATTERN.fullmatch(token):
            return token
        return None

    def current_user(self, conn):
        token = self.bearer_token()
        if not token:
            return None
        return conn.execute(
            """
            SELECT users.id, users.email
            FROM sessions JOIN users ON users.id = sessions.user_id
            WHERE sessions.token_hash = %s AND sessions.expires_at > now()
            """,
            (token_digest(token),),
        ).fetchone()

    def do_OPTIONS(self):
        self.send_response(204)
        origin = self.headers.get("Origin", "").rstrip("/")
        if origin in FRONTEND_ORIGINS:
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Vary", "Origin")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, PUT, OPTIONS")
            self.send_header(
                "Access-Control-Allow-Headers", "Authorization, Content-Type"
            )
            self.send_header("Access-Control-Max-Age", "600")
        self.end_headers()

    def do_GET(self):
        if self.path == "/health":
            try:
                with connection() as conn:
                    conn.execute("SELECT 1")
                self.send_json(200, {"status": "ok"})
            except psycopg.Error:
                logging.exception("Health check could not reach the database")
                self.send_json(503, {"error": "Database is unavailable."})
            return
        if self.path not in ("/api/state", "/api/me"):
            self.send_json(404, {"error": "Not found."})
            return
        try:
            with connection() as conn:
                user = self.current_user(conn)
                if not user:
                    self.send_json(401, {"error": "Sign in to continue."})
                    return
                if self.path == "/api/me":
                    self.send_json(200, {"id": user["id"], "email": user["email"]})
                    return
                self.send_json(200, self.get_state(conn, user["id"]))
        except psycopg.Error:
            logging.exception("Could not load user data")
            self.send_json(500, {"error": "Could not load your data."})

    def do_POST(self):
        if self.path in ("/api/register", "/api/login"):
            self.authenticate()
            return
        if self.path == "/api/logout":
            self.logout()
            return
        if self.path == "/api/transactions":
            self.create_transaction()
            return
        if self.path == "/api/savings":
            self.create_savings_contribution()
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
            with connection() as conn:
                user = self.current_user(conn)
                if not user:
                    self.send_json(401, {"error": "Sign in to continue."})
                    return
                conn.execute(
                    """
                    INSERT INTO settings (user_id, budget_paise, goal_paise)
                    VALUES (%s, %s, %s)
                    ON CONFLICT (user_id) DO UPDATE SET
                        budget_paise = EXCLUDED.budget_paise,
                        goal_paise = EXCLUDED.goal_paise
                    """,
                    (user["id"], budget_paise, goal_paise),
                )
                self.send_json(200, self.get_state(conn, user["id"]))
        except ValueError as error:
            self.send_json(400, {"error": str(error)})
        except psycopg.Error:
            logging.exception("Could not save budget")
            self.send_json(500, {"error": "Could not save your budget."})

    def authenticate(self):
        try:
            payload = self.read_json()
            email = payload.get("email")
            password = payload.get("password")
            if not isinstance(email, str):
                raise ValueError("Enter a valid email address.")
            email = email.strip().lower()
            if len(email) > 254 or not EMAIL_PATTERN.fullmatch(email):
                raise ValueError("Enter a valid email address.")
            if not isinstance(password, str) or not 10 <= len(password) <= 128:
                raise ValueError("Password must be between 10 and 128 characters.")
            with connection() as conn:
                if self.path == "/api/register":
                    user = conn.execute(
                        """
                        INSERT INTO users (email, password_hash)
                        VALUES (%s, %s)
                        ON CONFLICT (email) DO NOTHING
                        RETURNING id, email
                        """,
                        (email, password_hash(password)),
                    ).fetchone()
                    if not user:
                        self.send_json(409, {"error": "An account already uses that email."})
                        return
                    conn.execute(
                        "INSERT INTO settings (user_id) VALUES (%s) ON CONFLICT DO NOTHING",
                        (user["id"],),
                    )
                else:
                    user = conn.execute(
                        "SELECT id, email, password_hash FROM users WHERE email = %s",
                        (email,),
                    ).fetchone()
                    if not user or not verify_password(
                        password, user["password_hash"] if user else ""
                    ):
                        self.send_json(401, {"error": "Email or password is incorrect."})
                        return
                token = create_session(conn, user["id"])
            self.send_json(
                200 if self.path == "/api/login" else 201,
                {"token": token, "user": {"id": user["id"], "email": user["email"]}},
            )
        except ValueError as error:
            self.send_json(400, {"error": str(error)})
        except psycopg.Error:
            logging.exception("Could not authenticate user")
            self.send_json(500, {"error": "Could not create or access your account."})

    def logout(self):
        token = self.bearer_token()
        if not token:
            self.send_json(401, {"error": "Sign in to continue."})
            return
        try:
            with connection() as conn:
                conn.execute(
                    "DELETE FROM sessions WHERE token_hash = %s", (token_digest(token),)
                )
            self.send_json(200, {"status": "signed out"})
        except psycopg.Error:
            logging.exception("Could not sign out user")
            self.send_json(500, {"error": "Could not sign out."})

    def get_state(self, conn, user_id):
        conn.execute(
            "INSERT INTO settings (user_id) VALUES (%s) ON CONFLICT DO NOTHING",
            (user_id,),
        )
        settings = conn.execute(
            "SELECT budget_paise, goal_paise FROM settings WHERE user_id = %s",
            (user_id,),
        ).fetchone()
        transactions = conn.execute(
            """
            SELECT id, title, amount_paise, category, spent_date
            FROM transactions WHERE user_id = %s
            ORDER BY spent_date DESC, id DESC
            """,
            (user_id,),
        ).fetchall()
        contributions = conn.execute(
            """
            SELECT id, amount_paise, contributed_date
            FROM savings_contributions WHERE user_id = %s
            ORDER BY contributed_date DESC, id DESC
            """,
            (user_id,),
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
                    "date": row["spent_date"].isoformat(),
                }
                for row in transactions
            ],
            "contributions": [
                {
                    "id": row["id"],
                    "amount": row["amount_paise"] / 100,
                    "date": row["contributed_date"].isoformat(),
                }
                for row in contributions
            ],
        }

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
                parsed_date = datetime.strptime(spent_date, "%Y-%m-%d").date()
            except ValueError as error:
                raise ValueError("Date must be a valid calendar date.") from error
            if parsed_date.isoformat() != spent_date:
                raise ValueError("Date must use YYYY-MM-DD format.")
            amount_paise = to_paise(
                payload.get("amount"), "Amount", allow_zero=False
            )
            with connection() as conn:
                user = self.current_user(conn)
                if not user:
                    self.send_json(401, {"error": "Sign in to continue."})
                    return
                conn.execute(
                    """
                    INSERT INTO transactions (user_id, title, amount_paise, category, spent_date)
                    VALUES (%s, %s, %s, %s, %s)
                    """,
                    (user["id"], title.strip(), amount_paise, category, spent_date),
                )
                self.send_json(201, self.get_state(conn, user["id"]))
        except ValueError as error:
            self.send_json(400, {"error": str(error)})
        except psycopg.Error:
            logging.exception("Could not save transaction")
            self.send_json(500, {"error": "Could not save the expense."})

    def create_savings_contribution(self):
        try:
            payload = self.read_json()
            contributed_date = payload.get("date")
            if not isinstance(contributed_date, str):
                raise ValueError("Date must be a valid calendar date.")
            try:
                parsed_date = datetime.strptime(contributed_date, "%Y-%m-%d").date()
            except ValueError as error:
                raise ValueError("Date must be a valid calendar date.") from error
            if parsed_date.isoformat() != contributed_date:
                raise ValueError("Date must use YYYY-MM-DD format.")
            amount_paise = to_paise(
                payload.get("amount"), "Amount", allow_zero=False
            )
            with connection() as conn:
                user = self.current_user(conn)
                if not user:
                    self.send_json(401, {"error": "Sign in to continue."})
                    return
                conn.execute(
                    """
                    INSERT INTO savings_contributions (user_id, amount_paise, contributed_date)
                    VALUES (%s, %s, %s)
                    """,
                    (user["id"], amount_paise, contributed_date),
                )
                self.send_json(201, self.get_state(conn, user["id"]))
        except ValueError as error:
            self.send_json(400, {"error": str(error)})
        except psycopg.Error:
            logging.exception("Could not save savings contribution")
            self.send_json(500, {"error": "Could not save the contribution."})

    def log_message(self, format_string, *args):
        logging.info("%s - %s", self.address_string(), format_string % args)


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    if not FRONTEND_ORIGINS:
        raise SystemExit("Set FRONTEND_ORIGIN to your deployed Vercel site URL.")
    initialize_database()
    port = int(os.environ.get("PORT", "8000"))
    server = ThreadingHTTPServer(("0.0.0.0", port), PocketPilotHandler)
    print(f"PocketPilot API is listening on port {port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping PocketPilot API.")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
