"""Activities = จุดที่คุยกับระบบภายนอก (ทุกตัวต้อง idempotent)"""
import os

import httpx
from temporalio import activity
from temporalio.exceptions import ApplicationError

from .models import MOCK_BASE_URL, Order


async def _call(system: str, path: str, payload: dict) -> dict:
    """เรียก mock service และแปลง error เป็นภาษา Temporal

    - 422 (business error) -> non-retryable: ไม่ต้อง retry, ให้ workflow ตัดสินใจ
    - 5xx / connection error -> retryable: Temporal retry ให้เองตาม RetryPolicy
    """
    info = activity.info()
    url = f"{MOCK_BASE_URL}/{system}/{path}"
    # idempotency key = workflow id + ชื่อ activity: retry กี่ครั้งก็ได้ผลเดิม
    headers = {"Idempotency-Key": f"{info.workflow_id}:{info.activity_type}"}
    activity.logger.info("calling %s (attempt %d)", url, info.attempt)
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            resp = await client.post(url, json=payload, headers=headers)
    except httpx.HTTPError as e:
        raise ApplicationError(f"{system} unreachable: {e!r}") from e
    if resp.status_code == 422:
        body = resp.json()
        raise ApplicationError(body.get("detail", "business error"),
                               type=body.get("type", "BusinessError"),
                               non_retryable=True)
    if resp.status_code >= 400:
        raise ApplicationError(f"{system} returned {resp.status_code}: {resp.text[:200]}")
    return resp.json()


@activity.defn
async def validate_order(order: Order) -> None:
    await _call("orders", "validate", {"order_id": order.order_id,
                                       "items": [i.__dict__ for i in order.items],
                                       "amount": order.amount})


@activity.defn
async def reserve_inventory(order: Order) -> str:
    r = await _call("inventory", "reserve", {"order_id": order.order_id,
                                             "items": [i.__dict__ for i in order.items]})
    return r["reservation_id"]


@activity.defn
async def release_inventory(reservation_id: str) -> None:
    await _call("inventory", "release", {"reservation_id": reservation_id})


@activity.defn
async def charge_payment(order: Order) -> str:
    r = await _call("payment", "charge", {"order_id": order.order_id,
                                          "amount": order.amount, "card": order.card})
    return r["payment_id"]


@activity.defn
async def refund_payment(payment_id: str) -> None:
    await _call("payment", "refund", {"payment_id": payment_id})


@activity.defn
async def post_to_erp(order: Order, payment_id: str) -> str:
    r = await _call("erp", "sales-orders", {"order_id": order.order_id,
                                            "amount": order.amount,
                                            "payment_id": payment_id})
    return r["doc_no"]


@activity.defn
async def send_notification(order: Order, message: str) -> None:
    # F5: จำลอง bug ในโค้ด (เปิดด้วย env NOTIFY_BUG=1 ตอนรัน worker)
    if os.environ.get("NOTIFY_BUG") == "1":
        raise RuntimeError("BUG: template variable 'customer_name' is undefined")
    await _call("notify", "send", {"to": order.customer_email, "message": message})


ALL_ACTIVITIES = [validate_order, reserve_inventory, release_inventory,
                  charge_payment, refund_payment, post_to_erp, send_notification]
