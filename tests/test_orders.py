import pytest

from conftest import valid_order
from eventflow.orders import ValidationError, order_id_for, parse_order


def test_valid_order_is_normalized_to_cents():
    order = parse_order(valid_order(items=[{"sku": "A", "quantity": 3, "unit_price": "0.10"}]), "id-1")
    assert order["items"] == [{"sku": "A", "quantity": 3, "unit_price_cents": 10}]
    assert order["total_cents"] == 30  # 3 x 0.10, exact: no float rounding


def test_numeric_price_is_accepted():
    assert parse_order(valid_order(items=[{"sku": "A", "quantity": 1, "unit_price": 12.5}]), "x")["total_cents"] == 1250


@pytest.mark.parametrize(
    ("override", "message"),
    [
        ({"customer_id": ""}, "customer_id"),
        ({"currency": "BTC"}, "currency"),
        ({"items": []}, "items must be a list"),
        ({"items": [{"sku": "A", "quantity": 0, "unit_price": "1"}]}, "quantity"),
        ({"items": [{"sku": "A", "quantity": True, "unit_price": "1"}]}, "quantity"),
        ({"items": [{"sku": "A", "quantity": 1, "unit_price": "-1"}]}, "unit_price"),
        ({"items": [{"sku": "A", "quantity": 1, "unit_price": "1.001"}]}, "unit_price"),
        ({"items": [{"sku": "A", "quantity": 1, "unit_price": "NaN"}]}, "unit_price"),
        ({"items": [{"sku": "", "quantity": 1, "unit_price": "1"}]}, "sku"),
        ({"items": ["not-an-object"]}, "items[0] must be an object"),
    ],
)
def test_invalid_orders_are_rejected(override, message):
    with pytest.raises(ValidationError) as e:
        parse_order(valid_order(**override), "id")
    assert any(message in err for err in e.value.errors)


def test_all_errors_are_reported_at_once():
    with pytest.raises(ValidationError) as e:
        parse_order({"customer_id": 7, "currency": "XXX", "items": "no"}, "id")
    assert len(e.value.errors) == 3


def test_body_must_be_an_object():
    with pytest.raises(ValidationError):
        parse_order(["a"], "id")


def test_idempotency_key_gives_a_stable_order_id():
    assert order_id_for("key-1") == order_id_for("key-1")
    assert order_id_for("key-1") != order_id_for("key-2")
    assert order_id_for(None) != order_id_for(None)
