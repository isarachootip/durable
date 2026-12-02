# ขั้นที่ 1: ออกแบบ Workflow นำร่อง — Order Fulfillment ข้ามระบบ

> เป้าหมาย: ใช้ workflow สมมติที่ "เหมือนงานจริงในองค์กร" เพื่อพิสูจน์ concept **durable execution** ของ Temporal
> คือ อึด (ไม่หายแม้ worker/server ดับ), ถึก (retry ได้เองจนกว่าปลายทางจะกลับมา), หาเจอว่าตายที่ไหน (event history), resume กลับได้ (ทำต่อจากจุดเดิม ไม่เริ่มใหม่)

ภาษา: **Python** (`temporalio` SDK) · โฟลเดอร์งาน: `C:\atgv\durable`

---

## 1. ภาพรวมกระบวนการ

ลูกค้าสั่งซื้อ → ระบบต้องวิ่งผ่าน 5 แอปพลิเคชัน (ใน PoC จะเป็น mock service ทั้งหมด)

| # | ระบบ (mock) | หน้าที่ |
|---|---|---|
| A | **Order Service** | รับคำสั่งซื้อ, ตรวจความถูกต้อง |
| B | **Inventory / WMS** | จองสต็อก |
| C | **Payment Gateway** | ตัดเงิน |
| D | **ERP** | สร้าง Sales Order + Invoice |
| E | **Notification** | แจ้งลูกค้า (Email/LINE) |

```
start(order)
  │
  ├─ 1. validate_order            (A)
  ├─ 2. reserve_inventory         (B)   ↩ compensate: release_inventory
  ├─ 3. charge_payment            (C)   ↩ compensate: refund_payment
  ├─ 4. post_to_erp               (D)   ← ERP ล่มได้นานเป็นชั่วโมง → retry ยาว
  ├─ 5. wait_for_shipment         (signal จากคลัง, timeout 3 วัน → durable timer)
  └─ 6. send_notification         (E)
end → status = COMPLETED
```

ถ้าล้มกลางทางแบบ "ไปต่อไม่ได้แน่ๆ" (เช่น บัตรถูกปฏิเสธ) → ย้อนทำ compensation ย้อนหลังตามลำดับ (Saga pattern)

---

## 2. การตั้งค่าหลัก

| รายการ | ค่า |
|---|---|
| Workflow ID | `order-{order_id}` (กันสั่งซ้ำ: ID เดียวกันรันซ้อนไม่ได้) |
| Task queue | `order-fulfillment` |
| Namespace | `default` (dev) |
| Idempotency key | ส่ง `order_id` + ชื่อ step ไปทุกระบบ เพื่อให้ retry แล้วไม่ตัดเงิน/สร้างเอกสารซ้ำ |

### Retry policy ต่อ activity

| Activity | Timeout ต่อครั้ง | Retry | Non-retryable |
|---|---|---|---|
| validate_order | 10s | 3 ครั้ง | `InvalidOrder` |
| reserve_inventory | 30s | ไม่จำกัด, backoff 1s→1m | `OutOfStock` |
| charge_payment | 30s | 5 ครั้ง | `PaymentDeclined` |
| post_to_erp | 60s | ไม่จำกัด, backoff 5s→10m (รอ ERP กลับมา) | `ErpValidationError` |
| send_notification | 15s | ไม่จำกัด, backoff 1s→5m | — |

---

## 3. สถานการณ์พังที่จะทดสอบ (Demo scenarios)

นี่คือหัวใจของ PoC — แต่ละข้อต้อง "เห็นกับตา" ใน Temporal Web UI

| ID | สถานการณ์ | วิธีทำให้พัง | สิ่งที่ต้องเห็น |
|---|---|---|---|
| **F1** | Worker ดับกลางทาง | kill process worker ระหว่าง step 4 | เปิด worker ใหม่ → ทำต่อที่ step 4 ไม่ตัดเงินซ้ำ |
| **F2** | ERP ล่ม | ตั้ง mock ERP ให้ตอบ 503 | UI โชว์ step 4 pending + error ล่าสุด + จำนวน attempt → เปิด ERP คืน → ไปต่อเอง |
| **F3** | บัตรถูกปฏิเสธ | ส่ง order ที่บัตร `DECLINED` | compensation: ปล่อยสต็อกคืน, workflow จบสถานะ FAILED พร้อมเหตุผล |
| **F4** | รอคนทำงาน (human-in-the-loop) | workflow หยุดรอ signal `shipment_confirmed` | query สถานะได้ตลอด, ส่ง signal แล้วไปต่อ, ถ้าเกิน 3 วัน → timeout branch |
| **F5** | Bug ในโค้ด activity | ใส่ bug ให้ notification throw | workflow ค้าง retry → แก้โค้ด → restart worker → ไปต่อจบได้ ไม่ต้องเริ่มใหม่ |
| **F6** | Temporal server restart | restart dev server (ใช้ไฟล์ DB) | workflow ทั้งหมดยังอยู่และทำงานต่อ |

---

## 4. โครงสร้างโปรเจกต์ที่จะสร้างในขั้นที่ 2–3

```
C:\atgv\durable\
├─ docs\
│   └─ 01-pilot-workflow.md        ← ไฟล์นี้
├─ pyproject.toml / requirements.txt
├─ src\order_flow\
│   ├─ workflows.py                 OrderFulfillmentWorkflow
│   ├─ activities.py                activity ทั้ง 6 + compensation
│   ├─ models.py                    dataclass Order, Result
│   ├─ worker.py                    รัน worker
│   └─ starter.py                   สั่งเริ่ม workflow / ส่ง signal / query
├─ mock_services\
│   └─ app.py                       FastAPI จำลอง A–E (สั่งให้ล่มได้ผ่าน env/endpoint)
├─ scenarios\                       สคริปต์ F1–F6
└─ README.md                        วิธีรัน + วิธี demo
```

---

## 5. เกณฑ์ว่าเสร็จ (Definition of Done สำหรับ PoC)

- [ ] รัน happy path จบได้ และเห็น event history ครบใน UI
- [ ] F1–F6 ทำซ้ำได้ด้วยสคริปต์ และผลตรงตามตาราง
- [ ] ไม่มีการตัดเงิน/สร้างเอกสาร ERP ซ้ำในทุกสถานการณ์
- [ ] README ให้คนอื่นรันตามได้บนเครื่อง Windows

## 6. สิ่งที่ต้องมีในเครื่อง (สำหรับขั้นที่ 2)

- Python 3.10+
- Temporal CLI (`temporal server start-dev`) — ไม่บังคับ Docker
- เข้าถึง internet เพื่อติดตั้ง `temporalio`, `fastapi`, `uvicorn`, `httpx`
