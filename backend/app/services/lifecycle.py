"""The order-status simulator.

Status is a function of time since placing, not a background job. It therefore
survives restarts and a sleeping free-tier server, and costs nothing while idle.
"""
from datetime import datetime

STAGES = ("PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED")
CANCELLABLE = {"PLACED", "ACCEPTED"}  # once cooking starts, it is too late


def status_at(placed_at: datetime, cancelled_at: datetime | None, at: datetime, stage_seconds: int) -> str:
    if cancelled_at:
        return "CANCELLED"
    stage = int((at - placed_at).total_seconds() // stage_seconds)
    return STAGES[max(0, min(stage, len(STAGES) - 1))]
