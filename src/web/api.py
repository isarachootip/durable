"""FastAPI routes for Demo Dashboard: Temporal orders, Mock services, and Worker control."""
from dataclasses import asdict

import httpx
from fastapi import APIRouter, HTTPException
from temporalio.client import Client, WorkflowExecutionStatus
from temporalio.exceptions import WorkflowAlreadyStartedError

from order_flow.models import MOCK_BASE_URL, TASK_QUEUE, TEMPORAL_ADDRESS, Order, OrderItem
from order_flow.workflows import OrderFulfillmentWorkflow

from .process_manager import worker_manager
from .schemas import (
    OrderView,
    OutageRequest,
    ShipOrderRequest,
    StartOrderRequest,
    SystemName,
    WorkerStartRequest,
    WorkerStatusResponse,
)

router = APIRouter()
_client: Client | None = None


async def get_temporal_client() -> Client:
    global _client
    if _client is None:
        _client = await Client.connect(TEMPORAL_ADDRESS)
    return _client


def _wf_id(order_id: str) -> str:
    return order_id if order_id.startswith("order-") else f"order-{order_id}"


@router.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/api/orders", response_model=list[OrderView])
async def list_orders(limit: int = 25) -> list[OrderView]:
    try:
        client = await get_temporal_client()
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=503, detail=f"Temporal unavailable: {exc}") from exc

    items: list[OrderView] = []
    async for wf in client.list_workflows(page_size=limit):
        if not wf.id.startswith("order-"):
            continue
        order_id = wf.id.removeprefix("order-")
        exec_status = wf.status.name if wf.status is not None else "UNKNOWN"
        step: str | None = None
        pending_act: str | None = None
        attempt: int | None = None
        last_err: str | None = None

        handle = client.get_workflow_handle_for(OrderFulfillmentWorkflow.run, wf.id)
        if wf.status == WorkflowExecutionStatus.RUNNING:
            try:
                desc = await handle.describe()
                if desc.raw_description.pending_activities:
                    pa = desc.raw_description.pending_activities[0]
                    pending_act = pa.activity_type.name
                    attempt = pa.attempt
                    if pa.last_failure and pa.last_failure.message:
                        last_err = pa.last_failure.message[:160]
            except Exception:  # noqa: BLE001
                pass
            if worker_manager.status().running:
                try:
                    step = await handle.query(OrderFulfillmentWorkflow.status)
                except Exception:  # noqa: BLE001
                    step = "WAITING_WORKER"
            else:
                step = "WORKER_STOPPED"
        else:
            step = exec_status

        items.append(
            OrderView(
                workflow_id=wf.id,
                order_id=order_id,
                execution_status=exec_status,
                step=step,
                pending_activity=pending_act,
                attempt=attempt,
                last_error=last_err,
                start_time=wf.start_time.isoformat() if wf.start_time else None,
                ui_url=f"/temporal/namespaces/default/workflows/{wf.id}",
            )
        )
        if len(items) >= limit:
            break
    return items


@router.post("/api/orders")
async def start_order(req: StartOrderRequest) -> dict[str, str]:
    client = await get_temporal_client()
    order = Order(
        order_id=req.order_id,
        customer_email=req.customer_email,
        items=[OrderItem(req.sku, req.qty)],
        amount=req.amount,
        card="4000-DECLINED" if req.declined else "4111-OK",
        shipment_timeout_seconds=req.timeout_seconds,
    )
    wf_id = _wf_id(req.order_id)
    try:
        handle = await client.start_workflow(
            OrderFulfillmentWorkflow.run, order, id=wf_id, task_queue=TASK_QUEUE
        )
    except WorkflowAlreadyStartedError as exc:
        raise HTTPException(status_code=409, detail=f"Workflow '{wf_id}' already exists") from exc
    return {
        "workflow_id": handle.id,
        "order_id": req.order_id,
        "ui_url": f"/temporal/namespaces/default/workflows/{handle.id}",
    }


@router.post("/api/orders/{order_id}/ship")
async def ship_order(order_id: str, req: ShipOrderRequest) -> dict[str, str]:
    client = await get_temporal_client()
    handle = client.get_workflow_handle_for(OrderFulfillmentWorkflow.run, _wf_id(order_id))
    await handle.signal(OrderFulfillmentWorkflow.shipment_confirmed, req.tracking_no)
    return {"status": "signal_sent", "order_id": order_id, "tracking_no": req.tracking_no}


@router.get("/api/orders/{order_id}/result")
async def get_order_result(order_id: str) -> dict[str, object]:
    client = await get_temporal_client()
    handle = client.get_workflow_handle_for(OrderFulfillmentWorkflow.run, _wf_id(order_id))
    desc = await handle.describe()
    if desc.status != WorkflowExecutionStatus.COMPLETED:
        return {"workflow_id": handle.id, "execution_status": desc.status.name if desc.status else "UNKNOWN"}
    result = await handle.result()
    return asdict(result)


@router.get("/api/mock/stats")
async def mock_stats() -> dict[str, object]:
    async with httpx.AsyncClient(timeout=5.0) as client:
        resp = await client.get(f"{MOCK_BASE_URL}/admin/stats")
        resp.raise_for_status()
        return resp.json()


@router.post("/api/mock/outage/{system}")
async def mock_outage(system: SystemName, req: OutageRequest) -> dict[str, bool]:
    async with httpx.AsyncClient(timeout=5.0) as client:
        resp = await client.post(f"{MOCK_BASE_URL}/admin/outage/{system}", params={"down": str(req.down).lower()})
        resp.raise_for_status()
        return resp.json()


@router.post("/api/mock/reset")
async def mock_reset() -> dict[str, bool]:
    async with httpx.AsyncClient(timeout=5.0) as client:
        resp = await client.post(f"{MOCK_BASE_URL}/admin/reset")
        resp.raise_for_status()
        return resp.json()


@router.get("/api/worker/status", response_model=WorkerStatusResponse)
async def worker_status() -> WorkerStatusResponse:
    return worker_manager.status()


@router.post("/api/worker/start", response_model=WorkerStatusResponse)
async def worker_start(req: WorkerStartRequest) -> WorkerStatusResponse:
    return worker_manager.start(notify_bug=req.notify_bug)


@router.post("/api/worker/kill", response_model=WorkerStatusResponse)
async def worker_kill() -> WorkerStatusResponse:
    return worker_manager.kill()
