from datetime import date
from decimal import Decimal
from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException

from kiadasor import api


@pytest.fixture
def database(monkeypatch):
    connect = MagicMock()
    monkeypatch.setattr(api, "connect", connect)
    return connect.return_value.__enter__.return_value


@pytest.mark.parametrize(
    ("month", "first_day"),
    [
        pytest.param("2028-02", date(2028, 2, 1), id="leap-year-february"),
        pytest.param("2026-12", date(2026, 12, 1), id="december"),
        pytest.param("2027-01", date(2027, 1, 1), id="january"),
    ],
)
def test_uses_first_day_as_month_boundary_anchor(database, month, first_day):
    database.execute.return_value.fetchall.return_value = []

    api.get_summary(month)

    assert database.execute.call_count == 1
    assert database.execute.call_args.args[1] == (first_day, first_day)


def test_combines_category_counts_and_postgres_numeric_totals(database):
    database.execute.return_value.fetchall.return_value = [
        ("utazás", 1, Decimal("500")),
        ("étkezés", 2, Decimal("2000")),
    ]

    assert api.get_summary("2026-12").model_dump() == {
        "month": "2026-12",
        "transaction_count": 3,
        "total_huf": 2500,
        "categories": [
            {"category": "utazás", "total_huf": 500},
            {"category": "étkezés", "total_huf": 2000},
        ],
    }


def test_returns_zeroes_for_an_empty_month(database):
    database.execute.return_value.fetchall.return_value = []

    assert api.get_summary("2026-12").model_dump() == {
        "month": "2026-12",
        "transaction_count": 0,
        "total_huf": 0,
        "categories": [],
    }


def test_rejects_year_zero_before_querying_database(monkeypatch):
    connect = MagicMock()
    monkeypatch.setattr(api, "connect", connect)

    with pytest.raises(HTTPException) as error:
        api.get_summary("0000-12")

    assert error.value.status_code == 422
    connect.assert_not_called()
