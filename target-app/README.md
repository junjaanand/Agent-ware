# E-Commerce Microservice

A lightweight FastAPI e-commerce microservice used as the demo target for the **CanaryGate** watchdog agent.

## Quick Start

```bash
# 1. Install dependencies
pip install -r requirements.txt

# 2. Run the server (port 9000)
uvicorn main:app --host 0.0.0.0 --port 9000 --reload
```

The API is now live at **http://localhost:9000**.

## Endpoints

| Method | Path              | Description          |
|--------|-------------------|----------------------|
| GET    | `/health`         | Health check         |
| GET    | `/orders`         | List all orders      |
| GET    | `/orders/{id}`    | Get order by ID      |
| POST   | `/orders`         | Create a new order   |

### Create Order — example payload

```json
{
  "items": [
    { "product_id": "PROD-001", "quantity": 2 },
    { "product_id": "PROD-003", "quantity": 1 }
  ],
  "discount_code": "SAVE10"
}
```

Available discount codes: `SAVE10` (10%), `SAVE20` (20%), `HALF` (50%).

## Running Tests

```bash
pytest tests/ -v
```

## Project Structure

```
target-app/
├── main.py               # FastAPI app entry-point
├── db.py                 # In-memory product & order store
├── routes/
│   ├── health.py         # GET /health
│   └── orders.py         # Order CRUD endpoints
├── services/
│   └── pricing.py        # Pricing & discount logic
└── tests/
    ├── test_pricing.py   # Unit tests for pricing
    └── test_orders.py    # Endpoint integration tests
```
