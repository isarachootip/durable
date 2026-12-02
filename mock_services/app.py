"""Mock ของ 5 ระบบปลายทาง (Order, Inventory, Payment, ERP, Notification)

รัน: uvicorn mock_services.app:app --host 127.0.0.1 --port 18080
- ทุก endpoint รองรับ Idempotency-Key: ส่งซ้ำได้ผลเดิม ไม่สร้างรายการซ้ำ
- สั่งให้ระบบใดล่มได้: POST /admin/outage/{system}?down=true  (ตอบ 503)
- ดูสถิติว่าตัดเงิน/สร้างเอกสารกี่ครั้ง: GET /admin/stats
"""
import uuid
from typing import Dict

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse

app = FastAPI(title="Mock enterprise systems")

outages: Dict[str, bool] = {s: False for s in ("orders", "inventory", "payment", "erp", "notify")}
idem_cache: Dict[str, dict] = {}
stats = {"reservations": 0, "releases": 0, "charges": 0, "refunds": 0,
         "erp_docs": 0, "notifications": 0, "requests": 0}
notifications: list = []


def business_error(err_type: str, detail: str) -> JSONResponse:
    return JSONResponse(status_code=422, content={"type": err_type, "detail": detail})


def guard(system: str, key: str | None):
    stats["requests"] += 1
    if outages[system]:
        raise HTTPException(503, f"{system} is down (simulated outage)")
    if key and key in idem_cache:
        return idem_cache[key]
    return None


def remember(key: str | None, value: dict) -> dict:
    if key:
        idem_cache[key] = value
    return value


@app.post("/orders/validate")
async def validate(req: Request, idempotency_key: str | None = Header(None)):
    if (c := guard("orders", idempotency_key)) is not None:
        return c
    body = await req.json()
    if body["amount"] <= 0 or not body["items"]:
        return business_error("InvalidOrder", "amount must be > 0 and items not empty")
    return remember(idempotency_key, {"ok": True})


@app.post("/inventory/reserve")
async def reserve(req: Request, idempotency_key: str | None = Header(None)):
    if (c := guard("inventory", idempotency_key)) is not None:
        return c
    body = await req.json()
    if any(i["sku"] == "SKU-OUT" for i in body["items"]):
        return business_error("OutOfStock", "SKU-OUT is out of stock")
    stats["reservations"] += 1
    return remember(idempotency_key, {"reservation_id": f"RSV-{uuid.uuid4().hex[:6]}"})


@app.post("/inventory/release")
async def release(req: Request, idempotency_key: str | None = Header(None)):
    if (c := guard("inventory", idempotency_key)) is not None:
        return c
    stats["releases"] += 1
    return remember(idempotency_key, {"released": True})


@app.post("/payment/charge")
async def charge(req: Request, idempotency_key: str | None = Header(None)):
    if (c := guard("payment", idempotency_key)) is not None:
        return c
    body = await req.json()
    if "DECLINED" in body["card"]:
        return business_error("PaymentDeclined", "card declined by issuer")
    stats["charges"] += 1
    return remember(idempotency_key, {"payment_id": f"PAY-{uuid.uuid4().hex[:6]}"})


@app.post("/payment/refund")
async def refund(req: Request, idempotency_key: str | None = Header(None)):
    if (c := guard("payment", idempotency_key)) is not None:
        return c
    stats["refunds"] += 1
    return remember(idempotency_key, {"refunded": True})


@app.post("/erp/sales-orders")
async def erp(req: Request, idempotency_key: str | None = Header(None)):
    if (c := guard("erp", idempotency_key)) is not None:
        return c
    stats["erp_docs"] += 1
    return remember(idempotency_key, {"doc_no": f"SO-{stats['erp_docs']:06d}"})


@app.post("/notify/send")
async def notify(req: Request, idempotency_key: str | None = Header(None)):
    body = await req.json()
    if (c := guard("notify", idempotency_key and f"{idempotency_key}:{body['message']}")) is not None:
        return c
    stats["notifications"] += 1
    notifications.append(body)
    return remember(idempotency_key and f"{idempotency_key}:{body['message']}", {"sent": True})


# ---------- admin ----------
@app.post("/admin/outage/{system}")
async def set_outage(system: str, down: bool = True):
    if system not in outages:
        raise HTTPException(404, f"unknown system {system}")
    outages[system] = down
    return outages


@app.get("/admin/stats")
async def get_stats():
    return {"stats": stats, "outages": outages, "last_notifications": notifications[-5:]}


@app.post("/admin/reset")
async def reset():
    for k in stats:
        stats[k] = 0
    for k in outages:
        outages[k] = False
    idem_cache.clear()
    notifications.clear()
    return {"reset": True}
