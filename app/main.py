import os
import secrets
import sqlite3
from contextlib import closing
from pathlib import Path

from flask import Flask, jsonify, redirect, render_template, request, session

app = Flask(__name__)
app.config["DATABASE_PATH"] = os.getenv("DATABASE_PATH", "data/tasks.db")

# Single-worker demo fallback. Set a shared secret for multiple workers.
app.secret_key = os.getenv("PFA_SESSION_KEY") or secrets.token_hex(32)
app.config.update(
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SECURE=os.getenv("PFA_HTTPS") == "1",
    SESSION_COOKIE_NAME="pfa_tasks_session",
)


@app.after_request
def protect(response):
    response.headers.update(
        {
            "Content-Security-Policy": (
                "default-src 'none'; style-src 'self'; form-action 'self'; "
                "frame-ancestors 'none'; base-uri 'none'; object-src 'none'; "
                "script-src 'none'"
            ),
            "X-Frame-Options": "DENY",
            "X-Content-Type-Options": "nosniff",
            "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
            "Cross-Origin-Opener-Policy": "same-origin",
            "Cross-Origin-Resource-Policy": "same-origin",
            "Cross-Origin-Embedder-Policy": "require-corp",
            "Referrer-Policy": "no-referrer",
        }
    )
    if request.endpoint != "static":
        response.headers["Cache-Control"] = "no-store"
    return response


def connect_db():
    path = Path(app.config["DATABASE_PATH"])
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    db.execute(
        "CREATE TABLE IF NOT EXISTS tasks (id INTEGER PRIMARY KEY, title TEXT NOT NULL)"
    )
    db.commit()
    return db


@app.get("/")
def index():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    with closing(connect_db()) as db:
        tasks = db.execute("SELECT * FROM tasks").fetchall()
    return render_template("index.html", tasks=tasks)


@app.post("/tasks")
def add_task():
    expected = session.get("csrf_token")
    supplied = request.form.get("csrf_token", "")
    if not expected or not secrets.compare_digest(expected.encode(), supplied.encode()):
        return "Invalid CSRF token", 400
    title = request.form.get("title", "").strip()
    if not title or len(title) > 200:
        return "Invalid title", 400
    with closing(connect_db()) as db:
        db.execute("INSERT INTO tasks (title) VALUES (?)", (title,))
        db.commit()
    return redirect("/")


@app.get("/api/tasks")
def api_tasks():
    with closing(connect_db()) as db:
        tasks = db.execute("SELECT * FROM tasks").fetchall()
    return jsonify([dict(task) for task in tasks])


@app.get("/health")
def health():
    return jsonify({"status": "ok"})
