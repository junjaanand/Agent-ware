"""Order endpoints — create, list, and fetch orders."""

from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from db import ORDERS, next_order_id
from services.pricing import calculate_total

router = APIRouter(prefix="/orders", tags=["orders"])


# ---- request / response models -------------------------------------------

class OrderItem(BaseModel):
    product_id: str
    quantity: int = Field(ge=1, default=1)


class CreateOrderRequest(BaseModel):
    items: list[OrderItem] = Field(min_length=1)
    discount_code: Optional[str] = None


# ---- endpoints ------------------------------------------------------------

@router.post("", status_code=201)
async def create_order(payload: CreateOrderRequest):
    """Create a new order and return its details."""
    items_dicts = [item.model_dump() for item in payload.items]

    try:
        pricing = calculate_total(items_dicts, payload.discount_code)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    order_id = next_order_id()
    order = {
        "order_id": order_id,
        "status": "confirmed",
        "created_at": datetime.now(timezone.utc).isoformat(),
        **pricing,
    }
    ORDERS[order_id] = order
    return order


@router.get("")
async def list_orders():
    """Return all orders."""
    return list(ORDERS.values())


@router.get("/{order_id}")
async def get_order(order_id: str):
    """Fetch a single order by ID."""
    if order_id not in ORDERS:
        raise HTTPException(status_code=404, detail=f"Order {order_id} not found")
    return ORDERS[order_id]
