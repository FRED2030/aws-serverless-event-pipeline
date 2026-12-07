"""Order validation. Pure Python, no AWS calls, so it is fast to test.

Money is handled as integer cents end to end: no floats in the API, the queue,
DynamoDB or the events.
"""

import uuid
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation

CURRENCIES = {"EUR", "USD", "GBP"}
MAX_ITEMS = 50
MAX_QUANTITY = 100
# Fixed namespace: the same Idempotency-Key always maps to the same order_id.
IDEMPOTENCY_NAMESPACE = uuid.UUID("6f1c8a52-4d0e-4c2a-9a57-2f6a3e1c9b10")


class ValidationError(Exception):
    def __init__(self, errors: list[str]):
        super().__init__("; ".join(errors))
        self.errors = errors


def order_id_for(idempotency_key: str | None) -> str:
    if idempotency_key:
        return str(uuid.uuid5(IDEMPOTENCY_NAMESPACE, idempotency_key))
    return str(uuid.uuid4())


def _cents(value) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        raise ValueError
    amount = Decimal(str(value))
    if not amount.is_finite() or amount <= 0 or amount != amount.quantize(Decimal("0.01")):
        raise ValueError
    return int(amount * 100)


def parse_order(payload, order_id: str) -> dict:
    """Validate a raw request body and return the normalized order."""
    if not isinstance(payload, dict):
        raise ValidationError(["body must be a JSON object"])

    errors = []
    customer_id = payload.get("customer_id")
    if not isinstance(customer_id, str) or not 1 <= len(customer_id) <= 64:
        errors.append("customer_id must be a string of 1-64 characters")

    currency = payload.get("currency")
    if currency not in CURRENCIES:
        errors.append(f"currency must be one of {sorted(CURRENCIES)}")

    raw_items = payload.get("items")
    items = []
    if not isinstance(raw_items, list) or not 1 <= len(raw_items) <= MAX_ITEMS:
        errors.append(f"items must be a list of 1-{MAX_ITEMS} entries")
        raw_items = []
    for i, item in enumerate(raw_items):
        if not isinstance(item, dict):
            errors.append(f"items[{i}] must be an object")
            continue
        sku, qty = item.get("sku"), item.get("quantity")
        if not isinstance(sku, str) or not sku:
            errors.append(f"items[{i}].sku is required")
        if isinstance(qty, bool) or not isinstance(qty, int) or not 1 <= qty <= MAX_QUANTITY:
            errors.append(f"items[{i}].quantity must be an integer 1-{MAX_QUANTITY}")
        try:
            price = _cents(item.get("unit_price"))
        except (ValueError, InvalidOperation):
            errors.append(f"items[{i}].unit_price must be a positive amount with at most 2 decimals")
            price = 0
        items.append({"sku": sku, "quantity": qty, "unit_price_cents": price})

    if errors:
        raise ValidationError(errors)

    return {
        "order_id": order_id,
        "customer_id": customer_id,
        "currency": currency,
        "items": items,
        "total_cents": sum(i["quantity"] * i["unit_price_cents"] for i in items),
        "received_at": datetime.now(UTC).isoformat(timespec="milliseconds"),
    }
