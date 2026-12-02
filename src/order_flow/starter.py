"""CLI สำหรับสั่งงาน workflow

python -m order_flow.starter start <order_id> [--declined] [--timeout SEC] [--wait]
python -m order_flow.starter status <order_id>
python -m order_flow.starter ship <order_id> <tracking_no>
python -m order_flow.starter result <order_id>
"""
import argparse
import asyncio
import json
from dataclasses import asdict

from temporalio.client import Client

from .models import TASK_QUEUE, TEMPORAL_ADDRESS, Order, OrderItem
from .workflows import OrderFulfillmentWorkflow


def wf_id(order_id: str) -> str:
    return f"order-{order_id}"


async def main() -> None:
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("start"); s.add_argument("order_id")
    s.add_argument("--declined", action="store_true")
    s.add_argument("--timeout", type=int, default=3 * 24 * 3600)
    s.add_argument("--wait", action="store_true")
    for name in ("status", "result"):
        sub.add_parser(name).add_argument("order_id")
    sh = sub.add_parser("ship"); sh.add_argument("order_id"); sh.add_argument("tracking_no")
    a = p.parse_args()

    client = await Client.connect(TEMPORAL_ADDRESS)
    if a.cmd == "start":
        order = Order(order_id=a.order_id, customer_email="customer@example.com",
                      items=[OrderItem("SKU-001", 2)], amount=1500.0,
                      card="4000-DECLINED" if a.declined else "4111-OK",
                      shipment_timeout_seconds=a.timeout)
        h = await client.start_workflow(OrderFulfillmentWorkflow.run, order,
                                        id=wf_id(a.order_id), task_queue=TASK_QUEUE)
        print(f"started {h.id}  ->  http://localhost:8233/namespaces/default/workflows/{h.id}")
        if a.wait:
            print(json.dumps(asdict(await h.result()), indent=2))
        return
    h = client.get_workflow_handle_for(OrderFulfillmentWorkflow.run, wf_id(a.order_id))
    if a.cmd == "status":
        print(await h.query(OrderFulfillmentWorkflow.status))
    elif a.cmd == "ship":
        await h.signal(OrderFulfillmentWorkflow.shipment_confirmed, a.tracking_no)
        print("signal sent")
    elif a.cmd == "result":
        print(json.dumps(asdict(await h.result()), indent=2))


if __name__ == "__main__":
    asyncio.run(main())
