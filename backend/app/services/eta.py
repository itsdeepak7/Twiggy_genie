"""Delivery ETA = prep time + travel time. Pure functions, no I/O."""
from math import asin, ceil, cos, radians, sin, sqrt

ROAD_FACTOR = 1.3  # roads are longer than straight lines
SPEED_KMH = 25

# City centre first: it is the default address when only a city is known.
LOCALITIES: dict[str, dict[str, tuple[float, float]]] = {
    "Bengaluru": {"City Centre": (12.9716, 77.5946), "Koramangala": (12.9352, 77.6245),
                  "Indiranagar": (12.9784, 77.6408), "Malleshwaram": (13.0031, 77.5643)},
    "Mumbai": {"City Centre": (19.0760, 72.8777), "Bandra West": (19.0596, 72.8295),
               "Andheri East": (19.1155, 72.8727), "Dadar": (19.0178, 72.8478)},
    "Delhi": {"City Centre": (28.6139, 77.2090), "Connaught Place": (28.6315, 77.2167),
              "Hauz Khas": (28.5494, 77.2001), "Karol Bagh": (28.6519, 77.1909)},
    "Hyderabad": {"City Centre": (17.3850, 78.4867), "Banjara Hills": (17.4156, 78.4347),
                  "Secunderabad": (17.4399, 78.4983), "Charminar": (17.3616, 78.4747)},
    "Chennai": {"City Centre": (13.0827, 80.2707), "T Nagar": (13.0418, 80.2341),
                "Adyar": (13.0012, 80.2565), "Anna Nagar": (13.0850, 80.2101)},
    "Pune": {"City Centre": (18.5204, 73.8567), "Koregaon Park": (18.5362, 73.8940),
             "Kothrud": (18.5074, 73.8077), "Viman Nagar": (18.5679, 73.9143)},
}


def distance_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    a = (sin(radians(lat2 - lat1) / 2) ** 2
         + cos(radians(lat1)) * cos(radians(lat2)) * sin(radians(lng2 - lng1) / 2) ** 2)
    return 2 * 6371 * asin(sqrt(a))


def travel_minutes(km: float) -> float:
    return km * ROAD_FACTOR / SPEED_KMH * 60


def eta_minutes(prep: int, km: float) -> int:
    return ceil(prep + travel_minutes(km))  # round up: never promise earlier than we can do
