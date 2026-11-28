from flask_sqlalchemy import SQLAlchemy
from datetime import datetime
import json

db = SQLAlchemy()


class Catalog(db.Model):
    __tablename__ = "catalogs"
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(255), nullable=False)
    slug = db.Column(db.String(120), unique=True)
    description = db.Column(db.Text)


class CatalogValue(db.Model):
    __tablename__ = "catalog_values"
    id = db.Column(db.Integer, primary_key=True)
    catalog_id = db.Column(db.Integer, db.ForeignKey("catalogs.id"), nullable=False)
    name = db.Column(db.String(500), nullable=False)
    short_name = db.Column(db.String(500))
    params = db.Column(db.Text, default="{}")  # JSON-строка
    created_at = db.Column(db.DateTime)

    catalog = db.relationship("Catalog", backref="values")

    def get_params(self):
        try:
            return json.loads(self.params or "{}")
        except Exception:
            return {}


class ContractExecutor(db.Model):
    __tablename__ = "contract_executors"
    __table_args__ = (
        db.UniqueConstraint(
            "fio",
            "unavailable_from",
            "unavailable_to",
            name="uq_contract_executor_unavailable_period",
        ),
    )

    id = db.Column(db.Integer, primary_key=True)
    fio = db.Column(db.String(500), nullable=False, index=True)
    unavailable_from = db.Column(db.Date, nullable=False)
    unavailable_to = db.Column(db.Date, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)


class Organization(db.Model):
    __tablename__ = "organizations"
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(500), nullable=False, unique=True)
    short_name = db.Column(db.String(255))
    slang_name = db.Column(db.String(500))
    manager = db.Column(db.String(255))
    created_at = db.Column(db.DateTime)
    updated_at = db.Column(db.DateTime)

class CheckReport(db.Model):
    """Сохранённый результат проверки документа (для скачивания JSON)."""
    __tablename__ = "check_reports"

    id = db.Column(db.Integer, primary_key=True)
    filename = db.Column(db.String(500), nullable=False)
    time_sec = db.Column(db.Float, default=0.0)
    report_json = db.Column(db.Text, nullable=False)   # полный отчёт в JSON
    created_at = db.Column(db.DateTime, default=datetime.utcnow, index=True)

    def get_report(self) -> dict:
        try:
            return json.loads(self.report_json or "{}")
        except Exception:
            return {}