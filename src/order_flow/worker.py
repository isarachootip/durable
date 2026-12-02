"""รัน worker: python -m order_flow.worker"""
import asyncio
import logging

from temporalio.client import Client
from temporalio.worker import Worker

from .activities import ALL_ACTIVITIES
from .models import TASK_QUEUE, TEMPORAL_ADDRESS
from .workflows import OrderFulfillmentWorkflow


async def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    client = await Client.connect(TEMPORAL_ADDRESS)
    worker = Worker(client, task_queue=TASK_QUEUE,
                    workflows=[OrderFulfillmentWorkflow], activities=ALL_ACTIVITIES)
    logging.info("worker started on task queue '%s'", TASK_QUEUE)
    await worker.run()


if __name__ == "__main__":
    asyncio.run(main())
