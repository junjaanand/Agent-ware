"""Tests for the order endpoints."""

import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import pytest
from fastapi.testclient import TestClient

from main import app
from db import reset as reset_db


@pytest.fixture(autouse=True)
def _clean_db():
    """Reset the in-memory DB before every test."""
    reset_db()
    yield
    reset_db()


client = TestClient(app)


# ---------------------------------------------------------------------------
# Health
# ---------------------------------------------------------------------------

def test_health():
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


# ---------------------------------------------------------------------------
# POST /orders
# ---------------------------------------------------------------------------

class TestCreateOrder:
    def test_create_simple_order(self):
        resp = client.post("/orders", json={
            "items": [{"product_id": "PROD-001", "quantity": 1}],
        })
        assert resp.status_code == 201
        data = resp.json()
        assert data["order_id"] == "ORD-0001"
        assert data["status"] == "confirmed"
        assert data["total"] == pytest.approx(29.99)

    def test_create_order_with_discount(self):
        resp = client.post("/orders", json={
            "items": [{"product_id": "PROD-002", "quantity": 2}],
            "discount_code": "SAVE20",
        })
        assert resp.status_code == 201
        data = resp.json()
        assert data["discount_amount"] == pytest.approx(36.0)
        assert data["total"] == pytest.approx(143.98)

    def test_create_order_bad_product(self):
        resp = client.post("/orders", json={
            "items": [{"product_id": "NOPE", "quantity": 1}],
        })
        assert resp.status_code == 400


# ---------------------------------------------------------------------------
# GET /orders  &  GET /orders/{id}
# ---------------------------------------------------------------------------

class TestGetOrders:
    def test_list_empty(self):
        resp = client.get("/orders")
        assert resp.status_code == 200
        assert resp.json() == []

    def test_get_order_by_id(self):
        create = client.post("/orders", json={
            "items": [{"product_id": "PROD-003", "quantity": 1}],
        })
        order_id = create.json()["order_id"]

        resp = client.get(f"/orders/{order_id}")
        assert resp.status_code == 200
        assert resp.json()["order_id"] == order_id

    def test_get_missing_order(self):
        resp = client.get("/orders/ORD-9999")
        assert resp.status_code == 404

    def test_list_after_creation(self):
        client.post("/orders", json={
            "items": [{"product_id": "PROD-001", "quantity": 1}],
        })
        client.post("/orders", json={
            "items": [{"product_id": "PROD-004", "quantity": 1}],
        })
        resp = client.get("/orders")
        assert resp.status_code == 200
        assert len(resp.json()) == 2
