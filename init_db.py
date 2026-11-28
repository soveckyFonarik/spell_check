"""
Загружает справочники из БД в словари NLP и «дообучает» Natasha:
  * заполняет EntityDicts (словари ФИО/топонимов/организаций);
  * добавляет пользовательские слова в SpellChecker, чтобы они не
    считались ошибками (это и есть «дообучение» орфографии).
"""
import re

from models import db, CatalogValue, Organization
from services import nlp


def warm_up():
    """Вызывается при старте приложения."""
    # 1) Собираем строки для построения словарей
    fio_rows = (
        db.session.query(CatalogValue.id, CatalogValue.name,
                         CatalogValue.short_name, CatalogValue.params)
        .filter(CatalogValue.catalog_id == 1)
        .all()
    )
    topo_rows = (
        db.session.query(CatalogValue.id, CatalogValue.name, CatalogValue.short_name)
        .filter(CatalogValue.catalog_id == 2)
        .all()
    )
    org_rows = (
        db.session.query(Organization.id, Organization.name,
                         Organization.short_name, Organization.slang_name,
                         Organization.manager)
        .all()
    )
    catalog_terms = db.session.query(CatalogValue.name, CatalogValue.short_name).all()

    nlp.build_dicts(fio_rows, topo_rows, org_rows)

    # 2) «Дообучение» SpellChecker: добавляем все нормализованные ключи
    #    в known-список, чтобы они не подсвечивались как ошибки.
    extra = set()
    for key in nlp.DICTS.fio.keys():
        extra.update(key.split())
    for key in nlp.DICTS.toponyms.keys():
        extra.update(key.split())
    for key in nlp.DICTS.organizations.keys():
        extra.update(key.split())
    for name, short_name in catalog_terms:
        for value in (name, short_name):
            if value:
                nlp.DICTS.protected_words.update(
                    re.findall(r"[а-яёa-z0-9]+", value.lower().replace("ё", "е"))
                )

    # pyspellchecker позволяет расширять словарь через word_frequency
    for w in extra:
        w = w.lower().replace("ё", "е")
        if w and not w.isdigit():
            nlp._spell_ru.word_frequency.load_words([w])
    nlp._w_ok_cache.clear()

    print(f"[warm_up] loaded: fio={len(nlp.DICTS.fio)}, "
          f"toponyms={len(nlp.DICTS.toponyms)}, orgs={len(nlp.DICTS.organizations)}")