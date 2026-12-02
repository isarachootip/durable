r"""รันสถานการณ์พัง F1-F5 แบบอัตโนมัติ (F6 ดู README)

ต้องเปิด Temporal dev server ไว้ก่อน (scripts\start-server.ps1)
รัน:  .\.venv\Scripts\python scenarios\run_scenarios.py [F1 F2 ...]
สคริปต์นี้จะเปิด mock services + worker เอง และ kill worker ให้เห็นกับตา
"""
import asyncio
import os
import subprocess
import sys
import time
from pathlib import Path

import httpx

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from temporalio.client import Client, WorkflowHandle  # noqa: E402

from order_flow.models import TASK_QUEUE, Order, OrderItem  # noqa: E402
from order_flow.workflows import OrderFulfillmentWorkflow  # noqa: E402

MOCK = "http://127.0.0.1:18080"
RUN = time.strftime("%H%M%S")
UI = "http://localhost:8233/namespaces/default/workflows/"


def log(msg: str) -> None:
    print(f"  {time.strftime('%H:%M:%S')}  {msg}", flush=True)


class Procs:
    def __init__(self) -> None:
        self.mock = None
        self.worker = None

    def start_mock(self) -> None:
        self.mock = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "mock_services.app:app", "--host", "127.0.0.1", "--port", "18080",
             "--log-level", "warning"], cwd=ROOT)
        for _ in range(50):
            if self.mock.poll() is not None:
                raise RuntimeError("mock services exited (port 18080 in use?)")
            try:
                if "stats" in httpx.get(f"{MOCK}/admin/stats", timeout=1).json():
                    return
            except (httpx.HTTPError, ValueError):
                pass
            finally:
                time.sleep(0.2)
        raise RuntimeError("mock services did not start")

    def start_worker(self, bug: bool = False) -> None:
        env = dict(os.environ, PYTHONPATH=str(ROOT / "src"))
        if bug:
            env["NOTIFY_BUG"] = "1"
        self.worker = subprocess.Popen([sys.executable, "-m", "order_flow.worker"],
                                       cwd=ROOT, env=env,
                                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        time.sleep(2)
        log(f"worker started (pid {self.worker.pid}{', NOTIFY_BUG=1' if bug else ''})")

    def kill_worker(self) -> None:
        if self.worker:
            self.worker.kill()  # hard kill เหมือนเครื่องดับ
            self.worker.wait()
            log(f"💥 worker KILLED (pid {self.worker.pid})")
            self.worker = None

    def stop_all(self) -> None:
        self.kill_worker()
        if self.mock:
            self.mock.kill()


def admin(path: str, **params) -> dict:
    return httpx.post(f"{MOCK}/admin/{path}", params=params, timeout=5).json()


def stats() -> dict:
    return httpx.get(f"{MOCK}/admin/stats", timeout=5).json()["stats"]


async def start(client: Client, oid: str, declined=False, timeout=3600) -> WorkflowHandle:
    order = Order(order_id=oid, customer_email="customer@example.com",
                  items=[OrderItem("SKU-001", 2)], amount=1500.0,
                  card="4000-DECLINED" if declined else "4111-OK",
                  shipment_timeout_seconds=timeout)
    h = await client.start_workflow(OrderFulfillmentWorkflow.run, order,
                                    id=f"order-{oid}", task_queue=TASK_QUEUE)
    log(f"started {h.id}  ({UI}{h.id})")
    return h


async def wait_step(h: WorkflowHandle, step: str, timeout=60) -> None:
    end = time.time() + timeout
    while time.time() < end:
        s = await h.query(OrderFulfillmentWorkflow.status)
        if s == step:
            log(f"status = {s}")
            return
        await asyncio.sleep(0.5)
    raise AssertionError(f"never reached {step}")


async def pending(h: WorkflowHandle):
    d = await h.describe()
    return list(d.raw_description.pending_activities)


def check(cond: bool, msg: str) -> None:
    log(("✅ " if cond else "❌ ") + msg)
    if not cond:
        raise AssertionError(msg)


# ---------------- scenarios ----------------
async def f1(c: Client, p: Procs) -> None:
    """Worker ดับกลางทาง -> worker ใหม่ทำต่อจากจุดเดิม ไม่ตัดเงินซ้ำ"""
    h = await start(c, f"F1-{RUN}")
    await wait_step(h, "5_WAIT_FOR_SHIPMENT")
    before = stats()
    p.kill_worker()
    log("ระหว่างที่ไม่มี worker: workflow ยังอยู่ใน server, ส่ง signal ได้")
    await h.signal(OrderFulfillmentWorkflow.shipment_confirmed, "TRK-F1")
    await asyncio.sleep(2)
    p.start_worker()
    r = await h.result()
    after = stats()
    check(r.status == "COMPLETED", f"status {r.status}, tracking {r.tracking_no}")
    check(after["charges"] == before["charges"], "ไม่มีการตัดเงินซ้ำหลัง worker restart")
    check(after["erp_docs"] == before["erp_docs"], "ไม่มีการสร้างเอกสาร ERP ซ้ำ")


async def f2(c: Client, p: Procs) -> None:
    """ERP ล่ม -> retry เองจนกว่า ERP กลับมา"""
    admin("outage/erp", down="true")
    log("💥 ERP DOWN")
    h = await start(c, f"F2-{RUN}")
    await wait_step(h, "4_POST_TO_ERP")
    await asyncio.sleep(12)
    pa = await pending(h)
    check(bool(pa) and pa[0].attempt >= 2,
          f"pending '{pa[0].activity_type.name}' attempt={pa[0].attempt}, "
          f"last error: {pa[0].last_failure.message[:60]}")
    admin("outage/erp", down="false")
    log("ERP UP again")
    await wait_step(h, "5_WAIT_FOR_SHIPMENT", timeout=90)
    await h.signal(OrderFulfillmentWorkflow.shipment_confirmed, "TRK-F2")
    r = await h.result()
    check(r.status == "COMPLETED" and r.erp_doc_no is not None,
          f"status {r.status}, ERP doc {r.erp_doc_no}")


async def f3(c: Client, p: Procs) -> None:
    """บัตรถูกปฏิเสธ -> Saga compensation คืนสต็อก"""
    before = stats()
    h = await start(c, f"F3-{RUN}", declined=True)
    r = await h.result()
    after = stats()
    check(r.status == "FAILED", f"status {r.status}, reason: {r.reason}")
    check(r.compensations == ["release_inventory"], f"compensations {r.compensations}")
    check(after["releases"] - before["releases"] == 1, "สต็อกถูกคืน 1 ครั้ง")
    check(after["charges"] == before["charges"], "ไม่มีการตัดเงิน")


async def f4(c: Client, p: Procs) -> None:
    """รอคนยืนยัน: query ได้ตลอด, เกินเวลา -> timeout branch"""
    h = await start(c, f"F4-{RUN}", timeout=8)
    await wait_step(h, "5_WAIT_FOR_SHIPMENT")
    log("ไม่มีใครยืนยันส่งของ... รอ durable timer 8 วินาที")
    r = await h.result()
    check(r.status == "SHIPMENT_TIMEOUT", f"status {r.status}: {r.reason}")


async def f5(c: Client, p: Procs) -> None:
    """Bug ในโค้ด -> แก้แล้ว deploy worker ใหม่ -> ไปต่อได้ ไม่ต้องเริ่มใหม่"""
    p.kill_worker()
    p.start_worker(bug=True)
    h = await start(c, f"F5-{RUN}")
    await wait_step(h, "5_WAIT_FOR_SHIPMENT")
    await h.signal(OrderFulfillmentWorkflow.shipment_confirmed, "TRK-F5")
    await wait_step(h, "6_NOTIFY")
    await asyncio.sleep(6)
    pa = await pending(h)
    check(bool(pa) and pa[0].attempt >= 2,
          f"ค้างที่ '{pa[0].activity_type.name}' attempt={pa[0].attempt}: "
          f"{pa[0].last_failure.message[:60]}")
    log("🔧 'แก้ bug' แล้ว deploy worker ใหม่")
    p.kill_worker()
    p.start_worker(bug=False)
    r = await h.result()
    check(r.status == "COMPLETED", f"status {r.status} (ทำต่อจากขั้น notify, ไม่เริ่มใหม่)")


SCENARIOS = {"F1": f1, "F2": f2, "F3": f3, "F4": f4, "F5": f5}


async def main() -> None:
    chosen = [a.upper() for a in sys.argv[1:]] or list(SCENARIOS)
    client = await Client.connect("localhost:7233")
    p = Procs()
    p.start_mock()
    admin("reset")
    results = {}
    try:
        for name in chosen:
            print(f"\n=== {name}: {SCENARIOS[name].__doc__} ===")
            if p.worker is None:
                p.start_worker()
            try:
                await asyncio.wait_for(SCENARIOS[name](client, p), timeout=180)
                results[name] = "PASS"
            except Exception as e:  # noqa: BLE001
                results[name] = f"FAIL: {e!r}"
                log(f"❌ {e!r}")
    finally:
        print("\nmock stats:", stats())
        p.stop_all()
    print("\n=== SUMMARY ===")
    for k, v in results.items():
        print(f"  {k}: {v}")
    sys.exit(0 if all(v == "PASS" for v in results.values()) else 1)


if __name__ == "__main__":
    asyncio.run(main())
