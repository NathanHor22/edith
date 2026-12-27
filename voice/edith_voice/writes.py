"""Share a durable SQLite commit among small, nearly simultaneous badge requests."""
import asyncio
from collections import deque

from fastapi import HTTPException


class BadgeWrites:
    def __init__(self, store):
        self.store = store
        self.pending = {}

    async def __call__(self, operation):
        # One pump per application event loop. Only the pump touches its queue
        # while offloading synchronous database work to a thread.
        loop = asyncio.get_running_loop()
        if loop not in self.pending:
            queue = deque()
            self.pending[loop] = (queue, loop.create_task(self._flush(loop, queue)))
        queue, _ = self.pending[loop]
        future = loop.create_future()
        queue.append((operation, future))
        return await future

    def _commit(self, jobs):
        results = []
        with self.store.transaction(write=True) as db:
            for operation, _ in jobs:
                db.execute("SAVEPOINT badge")
                try:
                    result = operation(db)
                except HTTPException as error:
                    db.execute("ROLLBACK TO badge")
                    result = error
                db.execute("RELEASE badge")
                results.append(result)
        # A receipt can only leave the pump after the enclosing commit succeeds.
        return results

    async def _flush(self, loop, queue):
        jobs = []
        try:
            while queue:
                if len(queue) < 64:
                    await asyncio.sleep(0.003)
                jobs = [queue.popleft() for _ in range(min(64, len(queue)))]
                try:
                    results = await asyncio.to_thread(self._commit, jobs)
                except Exception as failure:
                    # A storage failure rolls back the entire transaction.
                    results = [failure] * len(jobs)
                for (_, future), result in zip(jobs, results, strict=True):
                    if not future.done():
                        if isinstance(result, Exception):
                            future.set_exception(result)
                        else:
                            future.set_result(result)
                jobs = []
        finally:
            self.pending.pop(loop, None)
            for _, future in (*jobs, *queue):
                future.cancel()
