r"""Smoke test: ยืนยันว่า Temporal dev server + Python SDK ทำงานได้
รัน: .\.venv\Scripts\python scripts\smoke_test.py
"""
import asyncio
import uuid
from datetime import timedelta

from temporalio import activity, workflow
from temporalio.client import Client
from temporalio.worker import Worker


@activity.defn
async def say_hello(name: str) -> str:
    return f"Hello, {name}!"


@workflow.defn
class HelloWorkflow:
    @workflow.run
    async def run(self, name: str) -> str:
        return await workflow.execute_activity(
            say_hello, name, start_to_close_timeout=timedelta(seconds=10)
        )


async def main() -> None:
    client = await Client.connect("localhost:7233")
    async with Worker(client, task_queue="smoke-test",
                      workflows=[HelloWorkflow], activities=[say_hello]):
        result = await client.execute_workflow(
            HelloWorkflow.run, "Temporal",
            id=f"smoke-{uuid.uuid4().hex[:8]}", task_queue="smoke-test",
        )
        print("RESULT:", result)


if __name__ == "__main__":
    asyncio.run(main())
