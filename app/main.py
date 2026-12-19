import os
import sqlite3
from contextlib import closing
from pathlib import Path

from flask import Flask, jsonify, redirect, render_template, request

app = Flask(__name__)
app.config["DATABASE_PATH"] = os.getenv("DATABASE_PATH", "data/tasks.db")

def connect_db():
    path = Path(app.config["DATABASE_PATH"])
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    db.execute(
        "CREATE TABLE IF NOT EXISTS tasks "
        "(id INTEGER PRIMARY KEY, title TEXT NOT NULL)"
    )
    db.commit()
    return db

@app.get("/")
def index():
    with closing(connect_db()) as db:
        tasks = db.execute("SELECT * FROM tasks").fetchall()
    return render_template("index.html", tasks=tasks)

@app.post("/tasks")
def add_task():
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
