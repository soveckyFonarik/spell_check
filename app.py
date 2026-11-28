import os
from flask import Flask, render_template, request, redirect, url_for, flash
from werkzeug.utils import secure_filename
from sqlalchemy import event

from config import Config
from models import db
from services.parser import parse_docx
from services.checker import run_check
from init_db import warm_up

app = Flask(__name__)
app.config.from_object(Config)
db.init_app(app)

ALLOWED_EXT = {"docx"}


def allowed_file(name: str) -> bool:
    return "." in name and name.rsplit(".", 1)[1].lower() in ALLOWED_EXT


def register_sqlite_pragma():
    """Включаем регистронезависимый LIKE для SQLite."""
    @event.listens_for(db.engine, "connect")
    def _sqlite_connect(dbapi_conn, _):
        dbapi_conn.execute("PRAGMA case_sensitive_like=OFF")


@app.before_request
def _ensure_db():
    with app.app_context():
        db.create_all()


@app.route("/", methods=["GET"])
def index():
    return render_template("index.html")


@app.route("/check", methods=["POST"])
def check():
    file = request.files.get("document")
    if not file or file.filename == "":
        flash("Выберите файл .docx", "danger")
        return redirect(url_for("index"))
    if not allowed_file(file.filename):
        flash("Поддерживается только формат .docx", "danger")
        return redirect(url_for("index"))

    filename = secure_filename(file.filename)
    path = os.path.join(app.config["UPLOAD_FOLDER"], filename)
    file.save(path)

    parsed = parse_docx(path)
    if parsed.error:
        flash(parsed.error, "danger")
        return redirect(url_for("index"))

    result = run_check(parsed.text)

    return render_template(
        "result.html",
        filename=filename,
        text=parsed.text,
        tokens=result["tokens"],
        entities=result["entities"],
        misspelled=result["misspelled"],
    )


if __name__ == "__main__":
    with app.app_context():
        db.create_all()
        register_sqlite_pragma()   # <-- регистрируем listener в app context
        warm_up()
    app.run(debug=True, host="0.0.0.0", port=5000)