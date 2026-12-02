"""Pydantic request and response schemas for the Durable Execution web API."""
from typing import Literal

from pydantic import BaseModel, Field

SystemName = Literal["orders", "inventory", "payment", "erp", "notify"]


class StartOrderRequest(BaseModel):
    order_id: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    customer_email: str = Field(default="customer@example.com", min_length=3, max_length=120)
    sku: str = Field(default="SKU-001", min_length=1, max_length=40)
    qty: int = Field(default=2, ge=1, le=999)
    amount: float = Field(default=1500.0, gt=0)
    declined: bool = False
    timeout_seconds: int = Field(default=3 * 24 * 3600, ge=3, le=30 * 24 * 3600)


class ShipOrderRequest(BaseModel):
    tracking_no: str = Field(min_length=1, max_length=64)


class OutageRequest(BaseModel):
    down: bool


class WorkerStartRequest(BaseModel):
    notify_bug: bool = False


class WorkerStatusResponse(BaseModel):
    running: bool
    pid: int | None = None
    notify_bug: bool = False


class OrderView(BaseModel):
    workflow_id: str
    order_id: str
    execution_status: str
    step: str | None = None
    pending_activity: str | None = None
    attempt: int | None = None
    last_error: str | None = None
    start_time: str | None = None
    ui_url: str
