import re
import unicodedata
from datetime import date, datetime


_DATE_PATTERN = r"\d{1,2}\.\d{1,2}\.\d{4}"
_CONTRACT_RANGE_RE = re.compile(
    rf"\bс\s*({_DATE_PATTERN})\s*(?:г\.?|года)?\s*"
    rf"(?:по|до)\s*({_DATE_PATTERN})\s*(?:г\.?|года)?\b",
    re.IGNORECASE,
)


def _normalize(value):
    return unicodedata.normalize("NFKC", str(value or "")).casefold().replace("ё", "е")


def _parse_ru_date(value):
    return datetime.strptime(value, "%d.%m.%Y").date()


def parse_contract_periods(text):
    periods = []
    for match in _CONTRACT_RANGE_RE.finditer(text):
        try:
            period = (_parse_ru_date(match.group(1)), _parse_ru_date(match.group(2)))
        except ValueError:
            continue
        if period not in periods:
            periods.append(period)
    return periods


def _parse_iso_date(value):
    if not value:
        return None
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(value)
    except (TypeError, ValueError):
        return None


def _make_warning(fio, message, kind):
    return {"fio": fio, "message": message, "kind": kind}


def check_staff_references(text, entities, employees, executor_periods):
    staff_by_id = {employee.id: employee for employee in employees}
    staff_params = {}
    for employee in employees:
        params = employee.get_params()
        staff_params[employee.id] = params if isinstance(params, dict) else {}
    periods_by_fio = {}
    for period in executor_periods:
        periods_by_fio.setdefault(_normalize(period.fio), []).append(period)
    staff_positions = {
        employee.id: str(staff_params[employee.id].get("post") or "").strip()
        for employee in employees
    }
    contract_periods = parse_contract_periods(text)
    warnings = []
    reported = set()

    def add_once(employee_id, kind, fio, message):
        key = (employee_id, kind)
        if key not in reported:
            reported.add(key)
            warnings.append(_make_warning(fio, message, kind))

    for entity in entities:
        if entity.get("type") != "fio" or entity.get("id") is None:
            continue
        employee = staff_by_id.get(entity["id"])
        if employee is None:
            continue

        fio = entity.get("text") or employee.name
        params = staff_params[employee.id]
        expected_post = staff_positions.get(employee.id, "")
        start = int(entity.get("span", (0, 0))[0])
        stop = int(entity.get("span", (0, 0))[1])
        context = text[max(0, start - 180):min(len(text), stop + 180)]
        normalized_context = _normalize(context)

        position_match = re.search(
            r"\bдолжност[ьи]\s*[:—-]\s*([^;\n,]+)",
            context,
            re.IGNORECASE,
        )
        if expected_post and position_match:
            actual_post = position_match.group(1).strip()
            if _normalize(actual_post) != _normalize(expected_post):
                add_once(
                    employee.id,
                    "position",
                    fio,
                    f"В документе указана должность «{actual_post}», "
                    f"а в справочнике — «{expected_post}».",
                )
        elif expected_post:
            other_positions = [
                position
                for employee_id, position in staff_positions.items()
                if employee_id != employee.id
                and position
                and re.search(rf"(?<!\w){re.escape(_normalize(position))}(?!\w)", normalized_context)
            ]
            if other_positions:
                add_once(
                    employee.id,
                    "position",
                    fio,
                    f"Рядом с ФИО указана должность «{other_positions[0]}», "
                    f"а в справочнике — «{expected_post}».",
                )

        if not contract_periods:
            add_once(
                employee.id,
                "contract_period",
                fio,
                "Не удалось распознать период договора; доступность сотрудника не проверена "
                "(ожидается «с ДД.ММ.ГГГГ по ДД.ММ.ГГГГ»).",
            )
            continue
        if len(contract_periods) > 1:
            add_once(
                employee.id,
                "contract_period",
                fio,
                "В документе найдено несколько периодов договора; доступность сотрудника "
                "не проверена однозначно.",
            )
            continue

        contract_start, contract_end = contract_periods[0]
        if contract_start > contract_end:
            add_once(
                employee.id,
                "contract_period",
                fio,
                "В периоде договора дата начала позже даты окончания.",
            )
            continue

        employment_start = _parse_iso_date(params.get("employment_start"))
        employment_end = _parse_iso_date(params.get("employment_end"))
        unavailable_periods = periods_by_fio.get(_normalize(employee.name), [])
        if not employment_start and not employment_end:
            if unavailable_periods:
                message = (
                    "В справочнике не заданы даты работы; проверены только явно указанные "
                    "периоды недоступности."
                )
            else:
                message = (
                    "В справочнике не заданы даты работы или периоды недоступности; "
                    "доступность сотрудника проверить нельзя."
                )
            add_once(
                employee.id,
                "availability_data",
                fio,
                message,
            )
            if not unavailable_periods:
                continue

        if (employment_start and contract_start < employment_start) or (
            employment_end and contract_end > employment_end
        ):
            start_text = employment_start.strftime("%d.%m.%Y") if employment_start else "не указано"
            end_text = employment_end.strftime("%d.%m.%Y") if employment_end else "не указано"
            add_once(
                employee.id,
                "availability",
                fio,
                f"Период договора {contract_start:%d.%m.%Y}–{contract_end:%d.%m.%Y} "
                f"выходит за период работы сотрудника в справочнике "
                f"({start_text}–{end_text}).",
            )

        for period in unavailable_periods:
            unavailable_start = _parse_iso_date(period.unavailable_from)
            unavailable_end = _parse_iso_date(period.unavailable_to)
            if (
                unavailable_start
                and unavailable_end
                and contract_start <= unavailable_end
                and unavailable_start <= contract_end
            ):
                add_once(
                    employee.id,
                    "availability",
                    fio,
                    f"Период договора пересекается с периодом недоступности сотрудника "
                    f"{unavailable_start:%d.%m.%Y}–{unavailable_end:%d.%m.%Y}.",
                )
                break

        if bool(employment_start) != bool(employment_end):
            add_once(
                employee.id,
                "availability_data",
                fio,
                "В справочнике указан только один край периода работы; "
                "проверка доступности неполная.",
            )

    return warnings
