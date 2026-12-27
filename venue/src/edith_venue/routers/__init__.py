from . import assignments, events, finalise, receipts

CORE_ROUTERS = (events.router, assignments.router, receipts.router, finalise.router)
