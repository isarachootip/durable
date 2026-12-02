import os
from dataclasses import dataclass, field
from typing import List, Optional

TASK_QUEUE = "order-fulfillment"
TEMPORAL_ADDRESS = os.environ.get("TEMPORAL_ADDRESS", "localhost:7233")
MOCK_BASE_URL = os.environ.get("MOCK_BASE_URL", "http://127.0.0.1:18080")


@dataclass
class OrderItem:
    sku: str
    qty: int


@dataclass
class Order:
    order_id: str
    customer_email: str
    items: List[OrderItem]
    amount: float
    card: str = "4111-OK"  # "4000-DECLINED" = บัตรถูกปฏิเสธ (F3)
    shipment_timeout_seconds: int = 3 * 24 * 3600  # 3 วัน (ลดลงได้เวลา demo)


@dataclass
class OrderResult:
    order_id: str
    status: str  # COMPLETED | FAILED | SHIPMENT_TIMEOUT
    reservation_id: Optional[str] = None
    payment_id: Optional[str] = None
    erp_doc_no: Optional[str] = None
    tracking_no: Optional[str] = None
    reason: Optional[str] = None
    compensations: List[str] = field(default_factory=list)
