from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import event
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


class Organization(db.Model):
    __tablename__ = "organizations"
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(500), nullable=False, unique=True)
    short_name = db.Column(db.String(255))
    slang_name = db.Column(db.String(500))  # через запятую
    manager = db.Column(db.String(255))
    created_at = db.Column(db.DateTime)
    updated_at = db.Column(db.DateTime)


# SQLite: включаем регистронезависимый LIKE
@event.listens_for(db.engine, "connect")
def _sqlite_connect(dbapi_conn, _):
    dbapi_conn.execute("PRAGMA case_sensitive_like=OFF")