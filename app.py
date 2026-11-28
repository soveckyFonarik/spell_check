import os
import json
from io import BytesIO
from datetime import datetime

from flask import Response, Flask, render_template, request, redirect, url_for, flash, send_file
from werkzeug.utils import secure_filename
from sqlalchemy import event
from flask_wtf.csrf import CSRFProtect

from config import Config
from models import db, CheckReport, Catalog, CatalogValue, Organization
from services.parser import parse_docx
from services.checker import run_check
from services.docx_export import save_corrected_docx
from init_db import warm_up
from forms import CatalogForm, CatalogValueForm


app = Flask(__name__)
app.config.from_object(Config)
db.init_app(app)
csrf = CSRFProtect(app)   # ✅ инициализация CSRF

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
    has_content = False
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
                "text": ptext[ts:te],
                "ok": t["ok"],
                "suggestions": t.get("suggestions", []),
                "start": t["start"],
                "stop": t["stop"],
            })
            cursor = te
            ti += 1
        if cursor < len(ptext):
            chunks.append({"type": "text", "value": ptext[cursor:]})
        if ptext.strip():
            has_content = True
        if has_content:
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


# ---------- Основные роуты ----------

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
        headers={"Content-Disposition": f"attachment; filename={base}_report.json"},
    )


@app.route("/download_corrected_docx/<int:report_id>", methods=["POST"])
def download_corrected_docx(report_id: int):
    report = db.session.get(CheckReport, report_id)
    if report is None:
        flash("Отчёт не найден", "danger")
        return redirect(url_for("index"))

    source_path = os.path.join(app.config["UPLOAD_FOLDER"], report.filename)
    if not os.path.isfile(source_path):
        flash("Исходный DOCX-файл не найден", "danger")
        return redirect(url_for("index"))

    raw_fixes = request.form.get("fixes")
    if raw_fixes is None:
        payload = request.get_json(silent=True)
        raw_fixes = payload.get("fixes") if isinstance(payload, dict) else None

    try:
        fixes_data = json.loads(raw_fixes) if isinstance(raw_fixes, str) else raw_fixes
    except (TypeError, json.JSONDecodeError):
        fixes_data = None

    fixes = []
    if isinstance(fixes_data, dict):
        for start, fix in fixes_data.items():
            if isinstance(fix, dict):
                fixes.append({
                    "start": start,
                    "stop": fix.get("stop"),
                    "original": fix.get("original"),
                    "correction": fix.get("correction"),
                })
    elif isinstance(fixes_data, list):
        fixes = fixes_data

    base = os.path.splitext(report.filename or "document")[0]
    output_name = f"{base}_corrected.docx"
    output_path = os.path.join(app.config["UPLOAD_FOLDER"], f".{report_id}_{secure_filename(output_name)}")

    try:
        save_corrected_docx(source_path, output_path, fixes)
    except Exception as exc:
        flash(f"Не удалось сохранить исправленный документ: {exc}", "danger")
        return redirect(url_for("index"))

    return send_file(
        output_path,
        mimetype="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        as_attachment=True,
        download_name=output_name,
    )


# ---------- Админка: справочники ----------

@app.route("/admin", methods=["GET"])
def admin_index():
    catalogs = Catalog.query.order_by(Catalog.name).all()
    return render_template("admin/index.html", catalogs=catalogs)


@app.route("/admin/catalog/<int:catalog_id>", methods=["GET"])
def catalog_view(catalog_id):
    catalog = db.session.get(Catalog, catalog_id)
    if not catalog:
        flash("Справочник не найден", "danger")
        return redirect(url_for("admin_index"))
    values = CatalogValue.query.filter_by(catalog_id=catalog_id).order_by(CatalogValue.name).all()
    return render_template("admin/catalog_view.html", catalog=catalog, values=values)


@app.route("/admin/catalog/<int:catalog_id>/values/import", methods=["POST"])
def catalog_values_import(catalog_id):
    catalog = db.session.get(Catalog, catalog_id)
    if not catalog:
        flash("Справочник не найден", "danger")
        return redirect(url_for("admin_index"))

    upload = request.files.get("file")
    if not upload or not upload.filename:
        flash("Выберите TXT-файл для загрузки", "danger")
        return redirect(url_for("catalog_view", catalog_id=catalog_id))
    if not upload.filename.lower().endswith(".txt"):
        flash("Поддерживаются только файлы .txt", "danger")
        return redirect(url_for("catalog_view", catalog_id=catalog_id))

    content = upload.read()
    try:
        try:
            text = content.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = content.decode("cp1251")
    except UnicodeDecodeError:
        flash("Не удалось прочитать файл. Используйте кодировку UTF-8 или Windows-1251", "danger")
        return redirect(url_for("catalog_view", catalog_id=catalog_id))

    lines = [(number, line.strip()) for number, line in enumerate(text.splitlines(), start=1)]
    entries = [(number, name) for number, name in lines if name]
    if not entries:
        flash("В TXT-файле нет наименований", "warning")
        return redirect(url_for("catalog_view", catalog_id=catalog_id))

    too_long = [str(number) for number, name in entries if len(name) > 500]
    if too_long:
        flash(
            f"Наименования в строках {', '.join(too_long[:10])} превышают лимит в 500 символов",
            "danger",
        )
        return redirect(url_for("catalog_view", catalog_id=catalog_id))

    existing_names = {
        value.name.strip().casefold()
        for value in CatalogValue.query.filter_by(catalog_id=catalog_id).all()
    }
    new_values = []
    seen_names = set()
    for _, name in entries:
        normalized = name.casefold()
        if normalized in existing_names or normalized in seen_names:
            continue
        seen_names.add(normalized)
        new_values.append(CatalogValue(
            catalog_id=catalog_id,
            name=name,
            params="{}",
            created_at=datetime.utcnow(),
        ))

    if not new_values:
        flash("Новых наименований не найдено: все значения уже есть в справочнике", "warning")
        return redirect(url_for("catalog_view", catalog_id=catalog_id))

    db.session.add_all(new_values)
    db.session.commit()
    warm_up()

    duplicate_count = len(entries) - len(new_values)
    message = f"Добавлено наименований: {len(new_values)}"
    if duplicate_count:
        message += f"; пропущено повторов: {duplicate_count}"
    flash(message, "success")
    return redirect(url_for("catalog_view", catalog_id=catalog_id))


@app.route("/admin/catalog/<int:catalog_id>/values/export", methods=["GET"])
def catalog_values_export(catalog_id):
    catalog = db.session.get(Catalog, catalog_id)
    if not catalog:
        flash("Справочник не найден", "danger")
        return redirect(url_for("admin_index"))

    values = CatalogValue.query.filter_by(catalog_id=catalog_id).order_by(CatalogValue.name).all()
    content = "\n".join(value.name for value in values)
    filename_base = secure_filename(catalog.slug or catalog.name) or f"catalog_{catalog_id}"
    return send_file(
        BytesIO(content.encode("utf-8")),
        mimetype="text/plain; charset=utf-8",
        as_attachment=True,
        download_name=f"{filename_base}.txt",
    )


@app.route("/admin/catalog/create", methods=["GET", "POST"])
@app.route("/admin/catalog/<int:catalog_id>/edit", methods=["GET", "POST"])
def catalog_edit(catalog_id=None):
    if catalog_id:
        catalog = db.session.get(Catalog, catalog_id)
        if not catalog:
            flash("Справочник не найден", "danger")
            return redirect(url_for("admin_index"))
        form = CatalogForm(obj=catalog)
        title = "Редактировать справочник"
    else:
        catalog = Catalog()
        form = CatalogForm()
        title = "Создать справочник"

    if form.validate_on_submit():
        form.populate_obj(catalog)

        if catalog.slug:
            existing = Catalog.query.filter_by(slug=catalog.slug).first()
            if existing and existing.id != catalog.id:
                flash(f"Slug «{catalog.slug}» уже занят", "danger")
                return render_template("admin/catalog_form.html", form=form, title=title)

        db.session.add(catalog)
        db.session.commit()
        flash("Справочник сохранён", "success")
        return redirect(url_for("admin_index"))

    return render_template("admin/catalog_form.html", form=form, title=title)


@app.route("/admin/catalog/<int:catalog_id>/delete", methods=["POST"])
def catalog_delete(catalog_id):
    catalog = db.session.get(Catalog, catalog_id)
    if not catalog:
        flash("Справочник не найден", "danger")
        return redirect(url_for("admin_index"))
    CatalogValue.query.filter_by(catalog_id=catalog_id).delete()
    db.session.delete(catalog)
    db.session.commit()
    warm_up()
    flash("Справочник удалён", "success")
    return redirect(url_for("admin_index"))


# ---------- Админка: значения справочника ----------

@app.route("/admin/catalog/<int:catalog_id>/value/create", methods=["GET", "POST"])
@app.route("/admin/value/<int:value_id>/edit", methods=["GET", "POST"])
def catalog_value_edit(catalog_id=None, value_id=None):
    if value_id:
        value = db.session.get(CatalogValue, value_id)
        if not value:
            flash("Значение не найдено", "danger")
            return redirect(url_for("admin_index"))
        catalog_id = value.catalog_id
        form = CatalogValueForm(obj=value)
        title = "Редактировать значение"
    else:
        value = CatalogValue(catalog_id=catalog_id)
        form = CatalogValueForm()
        title = "Добавить значение"

    if form.validate_on_submit():
        if form.params.data:
            try:
                json.loads(form.params.data)
            except Exception:
                form.params.errors = list(form.params.errors) + ["Некорректный JSON формат"]
                return render_template("admin/value_form.html", form=form, title=title, catalog_id=catalog_id)

        form.populate_obj(value)
        if not value.params:
            value.params = "{}"

        db.session.add(value)
        db.session.commit()
        warm_up()
        flash("Значение сохранено", "success")
        return redirect(url_for("catalog_view", catalog_id=catalog_id))

    return render_template("admin/value_form.html", form=form, title=title, catalog_id=catalog_id)


@app.route("/admin/value/<int:value_id>/delete", methods=["POST"])
def catalog_value_delete(value_id):
    value = db.session.get(CatalogValue, value_id)
    if not value:
        flash("Значение не найдено", "danger")
        return redirect(url_for("admin_index"))
    catalog_id = value.catalog_id
    db.session.delete(value)
    db.session.commit()
    warm_up()
    flash("Значение удалено", "success")
    return redirect(url_for("catalog_view", catalog_id=catalog_id))


if __name__ == "__main__":
    with app.app_context():
        db.create_all()
        register_sqlite_pragma()
        warm_up()
    app.run(debug=True, host="0.0.0.0", port=5001)