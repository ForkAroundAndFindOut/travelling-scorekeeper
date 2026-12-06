from backend.routing.matrix.models import Coverage, Point, TravelPair
from backend.routing.matrix.service import TravelEstimator
from backend.routing.providers.brouter import BRouter
from backend.routing.providers.osrm import Osrm


def test_private_road_fallback_returns_directed_geometry_and_skips_transfers_at_same_point():
    origin = Point(34.043, -118.2671, 'origin')
    destination = Point(36.1029, -115.1761, 'venue')
    same_point = Point(34.043, -118.2671, 'arena', 'first-stop')
    directed = TravelPair(origin, destination)
    first_stop = TravelPair(origin, same_point)
    calls = []

    def request(url, timeout):
        calls.append(url)
        return {'features': [{
            'properties': {'total-time': '14647', 'track-length': '428108'},
            'geometry': {'type': 'LineString', 'coordinates': [origin.coordinates, destination.coordinates]},
        }]}

    eastern = Coverage(((-80, 32), (-74, 32), (-74, 38), (-80, 38), (-80, 32)))
    service = TravelEstimator(Osrm('http://osrm', 'roads-version'), eastern,
                              fallback=BRouter('http://brouter', request=request))
    initial, road = service.estimate([first_stop, directed], 'roads-version')
    assert (initial.source, initial.base_meters) == ('same_location', 0)
    assert (road.status, road.source, road.base_seconds, road.base_meters) == ('ok', 'brouter', 14647, 428108)
    leg = service.geometry_for_estimate(road)
    assert leg.geometry_version == 'brouter-geojson-v1'
    assert leg.geojson['coordinates'] == [origin.coordinates, destination.coordinates]
    assert len(calls) == 1 and 'car-fast' in calls[0]
    assert service.estimate([directed], 'old-version')[0].status == 'unavailable'
    assert service.estimate([TravelPair(destination, origin)], 'roads-version')[0].status == 'out_of_coverage'
