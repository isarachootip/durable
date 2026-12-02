"""OrderFulfillmentWorkflow: Saga ข้าม 5 ระบบ

โค้ด workflow ต้อง deterministic (ห้ามเรียก network/สุ่ม/เวลาเครื่องตรงๆ)
เพราะ Temporal จะ replay event history เพื่อ "resume" ต่อจากจุดเดิม
"""
from datetime import timedelta
from typing import Optional

from temporalio import workflow
from temporalio.common import RetryPolicy
from temporalio.exceptions import ActivityError, ApplicationError

with workflow.unsafe.imports_passed_through():
    from . import activities as act
    from .models import Order, OrderResult

FOREVER = RetryPolicy(initial_interval=timedelta(seconds=1),
                      backoff_coefficient=2.0,
                      maximum_interval=timedelta(minutes=1))


@workflow.defn
class OrderFulfillmentWorkflow:
    def __init__(self) -> None:
        self._step = "STARTED"
        self._tracking_no: Optional[str] = None

    # ---- ดูสถานะได้ตลอดเวลา (Query) ----
    @workflow.query
    def status(self) -> str:
        return self._step

    # ---- คลังยืนยันส่งของ (Signal) ----
    @workflow.signal
    def shipment_confirmed(self, tracking_no: str) -> None:
        self._tracking_no = tracking_no

    @workflow.run
    async def run(self, order: Order) -> OrderResult:
        result = OrderResult(order_id=order.order_id, status="RUNNING")
        compensations = []  # stack ของงานที่ต้องย้อนถ้าล้ม

        try:
            self._step = "1_VALIDATE"
            await workflow.execute_activity(
                act.validate_order, order,
                start_to_close_timeout=timedelta(seconds=10),
                retry_policy=RetryPolicy(maximum_attempts=3,
                                         non_retryable_error_types=["InvalidOrder"]))

            self._step = "2_RESERVE_INVENTORY"
            result.reservation_id = await workflow.execute_activity(
                act.reserve_inventory, order,
                start_to_close_timeout=timedelta(seconds=30),
                retry_policy=RetryPolicy(maximum_interval=timedelta(minutes=1),
                                         non_retryable_error_types=["OutOfStock"]))
            compensations.append(("release_inventory", act.release_inventory,
                                  result.reservation_id))

            self._step = "3_CHARGE_PAYMENT"
            result.payment_id = await workflow.execute_activity(
                act.charge_payment, order,
                start_to_close_timeout=timedelta(seconds=30),
                retry_policy=RetryPolicy(maximum_attempts=5,
                                         non_retryable_error_types=["PaymentDeclined"]))
            compensations.append(("refund_payment", act.refund_payment,
                                  result.payment_id))

            self._step = "4_POST_TO_ERP"
            # ERP อาจล่มเป็นชั่วโมง -> retry ไม่จำกัด, backoff สูงสุด 10 นาที
            result.erp_doc_no = await workflow.execute_activity(
                act.post_to_erp, args=[order, result.payment_id],
                start_to_close_timeout=timedelta(seconds=60),
                retry_policy=RetryPolicy(initial_interval=timedelta(seconds=5),
                                         maximum_interval=timedelta(minutes=10),
                                         non_retryable_error_types=["ErpValidationError"]))

        except ActivityError as e:
            # ล้มแบบไปต่อไม่ได้ -> Saga compensation ย้อนหลัง
            reason = str(e.cause) if e.cause else str(e)
            self._step = "COMPENSATING"
            for name, fn, arg in reversed(compensations):
                await workflow.execute_activity(
                    fn, arg, start_to_close_timeout=timedelta(seconds=30),
                    retry_policy=FOREVER)
                result.compensations.append(name)
            result.status, result.reason = "FAILED", reason
            self._step = "FAILED"
            await self._notify(order, f"Order {order.order_id} failed: {reason}")
            return result

        # 5. รอคลังยืนยันส่งของ (durable timer: worker ดับก็ยังนับต่อ)
        self._step = "5_WAIT_FOR_SHIPMENT"
        try:
            await workflow.wait_condition(
                lambda: self._tracking_no is not None,
                timeout=timedelta(seconds=order.shipment_timeout_seconds))
        except TimeoutError:
            result.status = "SHIPMENT_TIMEOUT"
            result.reason = "warehouse did not confirm shipment in time"
            self._step = "SHIPMENT_TIMEOUT"
            await self._notify(order, f"Order {order.order_id} delayed, our team is on it")
            return result
        result.tracking_no = self._tracking_no

        self._step = "6_NOTIFY"
        await self._notify(order, f"Order {order.order_id} shipped: {result.tracking_no}")

        result.status = "COMPLETED"
        self._step = "COMPLETED"
        return result

    async def _notify(self, order: Order, message: str) -> None:
        await workflow.execute_activity(
            act.send_notification, args=[order, message],
            start_to_close_timeout=timedelta(seconds=15),
            retry_policy=RetryPolicy(maximum_interval=timedelta(minutes=5)))
