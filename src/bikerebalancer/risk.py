"""Turn "bikes now + predicted net flow" into a risk label and a number of bikes to move."""

import math
from dataclasses import dataclass

from bikerebalancer import config


@dataclass
class Assessment:
    predicted_bikes: float
    predicted_docks: float
    status: str  # "empty_risk", "full_risk", "warning" or "ok"
    van_change: int  # > 0: van picks bikes up, < 0: van drops bikes off


def assess(bikes: int, docks: int, net_flow: float) -> Assessment:
    slots = bikes + docks  # usable docks (broken ones are excluded)
    predicted = min(max(bikes + net_flow, 0), slots)
    free = slots - predicted

    status, change = "ok", 0
    if predicted < config.RISK_THRESHOLD and predicted <= free:
        status = "empty_risk"
        need = math.ceil(config.TARGET_LEVEL - predicted)
        change = -min(need, docks)  # cannot drop more bikes than there are free docks now
    elif free < config.RISK_THRESHOLD:
        status = "full_risk"
        need = math.ceil(config.TARGET_LEVEL - free)
        change = min(need, bikes)  # cannot collect more bikes than are there now
    elif min(predicted, free) < config.TARGET_LEVEL:
        status = "warning"
    return Assessment(predicted, free, status, change)
