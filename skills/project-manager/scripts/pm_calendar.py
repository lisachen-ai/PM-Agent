"""
List the days a project does not work: public holidays and weekends.
Usage:
  python3 pm.py calendar --country TW --from 2027-01-01 --to 2027-03-31 [--subdiv X] [--no-holidays] [--no-weekends]
    Prints {"ok": true, "excluded": [{"date": "2027-01-01", "name": "..."}]}. Needs no Google Sheet.
"""
import json
from datetime import date, timedelta

from pm_config import ProjectError, option_value
from pm_constants import WEEKEND_NAMES


def _default_provider(country: str, subdiv, years) -> dict:
    """{date: name} from the `holidays` package, imported only when used."""
    try:
        import holidays
    except ImportError:
        raise ProjectError("missing_dependency") from None
    try:
        return dict(holidays.country_holidays(country.upper(), subdiv=subdiv.upper() if subdiv else None, years=list(years)))
    except (NotImplementedError, KeyError):
        raise ProjectError("bad_country") from None


def excluded_days(country: str, start: date, end: date, *, subdiv: str = None, skip_holidays: bool = True,
                  skip_weekends: bool = True, provider=None) -> list:
    """Sorted [{"date", "name"}] of holidays and weekend days in start..end; a weekend holiday is listed once."""
    holiday_names = {}
    if skip_holidays:
        try:
            holiday_names = (provider or _default_provider)(country, subdiv, range(start.year, end.year + 1))
        except (NotImplementedError, KeyError):
            raise ProjectError("bad_country") from None
    result = []
    day = start
    while day <= end:
        name = holiday_names.get(day)
        if name is None and skip_weekends:
            name = WEEKEND_NAMES.get(day.weekday())
        if name is not None:
            result.append({"date": day.isoformat(), "name": name})
        day += timedelta(days=1)
    return result


def _parse_date(text) -> date:
    try:
        return date.fromisoformat(text)
    except (TypeError, ValueError):
        raise ProjectError("bad_date") from None


def run(cfg: dict, *args) -> None:
    args = list(args)
    start, end = _parse_date(option_value(args, "--from")), _parse_date(option_value(args, "--to"))
    if start > end:
        raise ProjectError("bad_date")
    country = option_value(args, "--country")
    if not country and "--no-holidays" not in args:
        raise ProjectError("bad_country")
    excluded = excluded_days(
        country or "", start, end, subdiv=option_value(args, "--subdiv"),
        skip_holidays="--no-holidays" not in args, skip_weekends="--no-weekends" not in args)
    print(json.dumps({"ok": True, "excluded": excluded}, ensure_ascii=False))
