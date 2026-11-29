"""
E-Commerce Microservice — FastAPI application entry-point.

Run with:
    uvicorn main:app --host 0.0.0.0 --port 9000 --reload
"""

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from routes.health import router as health_router
from routes.orders import router as orders_router

app = FastAPI(
    title="E-Commerce Microservice",
    description="Demo target service for the CanaryGate watchdog agent.",
    version="0.1.0",
)

# ---------------------------------------------------------------------------
# CORS — allow any origin so the canary agent and dashboards can reach us.
# ---------------------------------------------------------------------------
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ---------------------------------------------------------------------------
# Routers
# ---------------------------------------------------------------------------
app.include_router(health_router)
app.include_router(orders_router)


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="0.0.0.0", port=9000, reload=True)
