# Durable Execution PoC: Temporal + Python

PoC สำหรับรัน enterprise workflow ข้ามแอปพลิเคชันด้วย [Temporal](https://github.com/temporalio/temporal)
ตามหลัก **durable execution**: อึด (ไม่หายแม้ worker หรือ server ดับ), ถึก (retry เอง), หาเจอว่าตายที่ไหน (event history ใน UI), resume กลับได้ (ทำต่อจากจุดเดิม)

รายละเอียดการออกแบบอยู่ที่ [docs/01-pilot-workflow.md](docs/01-pilot-workflow.md)

## โครงสร้าง

```
tools\temporal.exe          Temporal CLI 1.10.1 (มี dev server ในตัว)
data\temporal.db            ข้อมูลของ dev server (เก็บถาวร: restart แล้ว workflow ยังอยู่)
.venv\                      Python 3.13 + temporalio 1.37.0
src\order_flow\
  models.py                 Order, OrderResult, ค่าคงที่
  activities.py             งานที่คุยกับระบบภายนอก (ใส่ Idempotency-Key ทุกครั้ง)
  workflows.py              OrderFulfillmentWorkflow (Saga + signal + query + durable timer)
  worker.py                 รัน worker
  starter.py                CLI: start / status / ship / result
mock_services\app.py        FastAPI จำลอง Order, Inventory, Payment, ERP, Notification (พอร์ต 18080)
scenarios\run_scenarios.py  ทดสอบสถานการณ์พัง F1–F5 อัตโนมัติ
scripts\start-server.ps1    เปิด Temporal dev server
scripts\smoke_test.py       Hello world ตรวจว่าระบบพร้อม
```

## วิธีรัน (PowerShell, เปิด 3 หน้าต่าง)

```powershell
cd C:\atgv\durable

# หน้าต่างที่ 1: Temporal server  ->  UI ที่ http://localhost:8233
powershell -ExecutionPolicy Bypass -File scripts\start-server.ps1

# หน้าต่างที่ 2: mock services
.\.venv\Scripts\python -m uvicorn mock_services.app:app --host 127.0.0.1 --port 18080

# หน้าต่างที่ 3: worker
$env:PYTHONPATH="C:\atgv\durable\src"; .\.venv\Scripts\python -m order_flow.worker
```

สั่งงาน (หน้าต่างที่ 4):

```powershell
$env:PYTHONPATH="C:\atgv\durable\src"
.\.venv\Scripts\python -m order_flow.starter start A001            # เริ่ม order
.\.venv\Scripts\python -m order_flow.starter status A001           # ดูว่าอยู่ขั้นไหน
.\.venv\Scripts\python -m order_flow.starter ship A001 TRK-123     # คลังยืนยันส่งของ (signal)
.\.venv\Scripts\python -m order_flow.starter result A001           # ผลลัพธ์
.\.venv\Scripts\python -m order_flow.starter start B001 --declined # บัตรถูกปฏิเสธ
```

ทำให้ระบบปลายทางล่ม/กลับมา:

```powershell
Invoke-RestMethod -Method Post "http://127.0.0.1:18080/admin/outage/erp?down=true"
Invoke-RestMethod -Method Post "http://127.0.0.1:18080/admin/outage/erp?down=false"
Invoke-RestMethod "http://127.0.0.1:18080/admin/stats"   # นับจำนวนการตัดเงิน/เอกสาร ERP
```

## ทดสอบสถานการณ์พังแบบอัตโนมัติ

เปิดแค่ Temporal server ไว้ (สคริปต์จะเปิด mock และ worker เอง)

```powershell
$env:PYTHONIOENCODING="utf-8"
.\.venv\Scripts\python scenarios\run_scenarios.py          # ทั้งหมด
.\.venv\Scripts\python scenarios\run_scenarios.py F2 F5    # เลือกบางข้อ
```

| ID | สถานการณ์ | ผลที่ได้ (รันจริง 1 ธ.ค. 2026) |
|---|---|---|
| F1 | kill worker ขณะรอส่งของ | worker ใหม่ทำต่อจนจบ, ตัดเงินและสร้างเอกสาร ERP ไม่ซ้ำ ✅ |
| F2 | ERP ล่ม (503) | UI แสดง `post_to_erp` attempt 3 + error ล่าสุด, ERP กลับมาแล้วไปต่อเอง ✅ |
| F3 | บัตรถูกปฏิเสธ | Saga คืนสต็อก, จบ FAILED พร้อมเหตุผล, ไม่มีการตัดเงิน ✅ |
| F4 | ไม่มีใครยืนยันส่งของ | durable timer หมดเวลา → SHIPMENT_TIMEOUT ✅ |
| F5 | bug ในโค้ด notification | ค้าง retry (attempt 4), deploy worker ที่แก้แล้ว → จบ COMPLETED ไม่ต้องเริ่มใหม่ ✅ |
| F6 | kill Temporal server | restart ด้วย `data\temporal.db` เดิม → workflow ยังอยู่ที่ขั้นรอส่งของ, signal แล้วจบ COMPLETED ✅ (ทดสอบมือ) |

### F6 ทดสอบด้วยมือ
1. เปิด server, mock, worker แล้ว `starter start F6` → status เป็น `5_WAIT_FOR_SHIPMENT`
2. ปิดหน้าต่าง Temporal server (Ctrl+C)
3. เปิดใหม่ด้วย `scripts\start-server.ps1`
4. `starter status F6` ยังได้ `5_WAIT_FOR_SHIPMENT` → `starter ship F6 TRK-F6` → `starter result F6` ได้ COMPLETED

## ดูใน Temporal UI
เปิด http://localhost:8233 → เลือก workflow → แท็บ **History** จะเห็นทุก event
(ActivityTaskScheduled / Started / Failed / Completed, Signal, Timer) และแท็บ **Pending Activities**
บอกว่าค้างที่ไหน retry ไปกี่ครั้ง error ล่าสุดคืออะไร

## หมายเหตุ
- พอร์ต 8000 ในเครื่องนี้มีโปรแกรมอื่นใช้อยู่ mock จึงใช้ 18080
- โค้ดใน `workflows.py` ต้อง deterministic (ห้ามเรียก network, สุ่ม หรืออ่านเวลาเครื่องตรงๆ) งานพวกนั้นต้องอยู่ใน activity

## Deploy บน Coolify (Single Container)
โปรเจกต์มี `Dockerfile` และ `docker-compose.yml` ที่รันครบทั้ง Temporal Server (Linux CLI), Mock 5 Systems, Worker และหน้า Web Demo Dashboard ใน container เดียว (พอร์ต `8000`):
- **Build Pack**: `Dockerfile` (หรือ `Docker Compose`)
- **Ports Exposes**: `8000`
- **Healthcheck**: `/health`
- **Persistent Storage (แนะนำ)**: mount volume ไปที่ `/app/data` เพื่อเก็บ `temporal.db` ข้าม redeploy
- **URL ที่เข้าถึงได้**:
  - `/` — Demo Dashboard (สั่ง Order, กด Ship Signal, จำลองระบบล่ม 503, Kill/Restart Worker)
  - `/temporal/` — Temporal Web UI (reverse proxy ในโดเมนเดียวกัน)
