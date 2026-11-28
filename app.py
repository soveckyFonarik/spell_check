import os
import json

from flask import Response, Flask, render_template, request, redirect, url_for, flash
from werkzeug.utils import secure_filename
from sqlalchemy import event

from config import Config
from models import db, CheckReport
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
    @event.listens_for(db.engine, "connect")
    def _sqlite_connect(dbapi_conn, _):
        dbapi_conn.execute("PRAGMA case_sensitive_like=OFF")


def build_paragraph_chunks(paragraphs, tokens):
    result = []
    ti = 0
    offset = 0
    for ptext, style in paragraphs:
        pstart = offset
        pend = offset + len(ptext)
        chunks = []
        cursor = 0
        while ti < len(tokens) and tokens[ti]["start"] < pend:
            t = tokens[ti]
            ts = max(0, t["start"] - pstart)
            te = min(len(ptext), t["stop"] - pstart)
            if ts >= len(ptext) or te <= ts:
                ti += 1
                continue
            if ts > cursor:
                chunks.append({"type": "text", "value": ptext[cursor:ts]})
            chunks.append({
                "type": "token",
                "text": ptext[ts:te],   # берём реальный срез, а не t["text"]
                "ok": t["ok"],
                "suggestions": t.get("suggestions", []),
                "start": t["start"],
                "stop": t["stop"],
            })
            cursor = te
            ti += 1
        if cursor < len(ptext):
            chunks.append({"type": "text", "value": ptext[cursor:]})
        result.append({"style": style, "chunks": chunks})
        offset = pend + 1
    return result


@app.template_filter("style_class")
def style_class(style_name: str) -> str:
    if not style_name:
        return "para"
    s = style_name.lower()
    if s == "title" or s.startswith("heading 1"):
        return "para h2"
    if s.startswith("heading 2"):
        return "para h3"
    if s.startswith("heading 3"):
        return "para h4"
    return "para"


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
    paragraphs = build_paragraph_chunks(parsed.paragraphs, result["tokens"])

    report_payload = {
        "filename": filename,
        "time_sec": result.get("time_sec", 0),
        "entities": result["entities"],
        "misspelled": result["misspelled"],
        "position_errors": result.get("position_errors", []),
    }
    report = CheckReport(
        filename=filename,
        time_sec=float(result.get("time_sec", 0) or 0),
        report_json=json.dumps(report_payload, ensure_ascii=False),
    )
    db.session.add(report)
    db.session.commit()

    return render_template(
        "result.html",
        report_id=report.id,
        filename=filename,
        paragraphs=paragraphs,
        entities=result["entities"],
        misspelled=result["misspelled"],
        time_sec=result.get("time_sec", 0),
        position_errors=result.get("position_errors", []),
    )


@app.route("/download_result/<int:report_id>", methods=["GET"])
def download_result(report_id: int):
    report = db.session.get(CheckReport, report_id)
    if report is None:
        flash("Отчёт не найден", "danger")
        return redirect(url_for("index"))

    try:
        payload = json.loads(report.report_json)
    except Exception:
        payload = {"raw": report.report_json}

    json_str = json.dumps(payload, ensure_ascii=False, indent=2)
    base = os.path.splitext(report.filename or "report")[0]

    return Response(
        json_str,
        mimetype="application/json",
        headers={
            "Content-Disposition": f"attachment; filename={base}_report.json"
        },
    )


if __name__ == "__main__":
    with app.app_context():
        db.create_all()
        register_sqlite_pragma()
        warm_up()
    app.run(debug=True, host="0.0.0.0", port=5001)