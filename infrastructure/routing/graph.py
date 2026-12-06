"""Build, serve, and measure a private digest-pinned regional OSRM graph."""

import argparse
import hashlib
import json
import os
from pathlib import Path
from shutil import copyfile
from statistics import median
from subprocess import run
from time import perf_counter

from backend.routing.geometry.service import geometry_for_estimate
from backend.routing.matrix.models import Coverage, Point, TravelPair
from backend.routing.matrix.service import TravelEstimator
from backend.routing.providers.osrm import Osrm

IMAGE = "ghcr.io/project-osrm/osrm-backend@sha256:b1ca5d72da456e82f81b8732a095c2357b00710099efa844040d1eb40b4b5386"
PLATFORM = "linux/amd64"
PROFILE = "/opt/car.lua"
PROFILE_SHA256 = "cb3df0546318665609606b746a1297f3d65ca3c2ff825f8a6f3c57247d86a2d3"
ALGORITHM = "ch"
REGION = Path(__file__).with_name("region.json")


def checksum(path: Path) -> str:
    result = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(4 * 1024 * 1024), b""):
            result.update(block)
    return result.hexdigest()


def digest(record: dict) -> str:
    return hashlib.sha256(json.dumps(record, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def docker(*args, capture=False):
    cmd = ["docker"]
    if os.environ.get("SCOREKEEPER_DOCKER_HOST"):
        cmd.extend(["--host", os.environ["SCOREKEEPER_DOCKER_HOST"]])
    return run([*cmd, *args], check=True, capture_output=capture, text=True).stdout


def graph_files(path):
    return {item.name: checksum(item) for item in sorted(path.glob("region.osrm*")) if item.is_file()}


def build(args):
    pbf = args.pbf.resolve(strict=True)
    if checksum(pbf) != args.sha256.lower():
        raise SystemExit("Input PBF SHA-256 does not match the pinned digest")
    region = json.loads(args.region.read_text(encoding="utf-8"))
    profile_hash = docker("run", "--rm", "--platform", PLATFORM, IMAGE, "sha256sum", PROFILE,
                          capture=True).split()[0]
    if profile_hash != PROFILE_SHA256:
        raise SystemExit("Pinned OSRM car profile does not match the recorded SHA-256")
    directory = args.directory.resolve()
    directory.mkdir(parents=True)
    mount = f"type=bind,source={directory},target=/data"
    copyfile(pbf, directory / "region.osm.pbf")
    docker("run", "--rm", "--platform", PLATFORM, "--mount", mount, IMAGE,
           "osrm-extract", "--threads", str(args.threads), "-p", PROFILE, "/data/region.osm.pbf")
    docker("run", "--rm", "--platform", PLATFORM, "--mount", mount, IMAGE,
           "osrm-contract", "--threads", str(args.threads), "/data/region.osrm")
    files = graph_files(directory)
    if "region.osrm.hsgr" not in files:
        raise SystemExit("OSRM did not produce the contracted CH graph")
    coverage_path = directory / "coverage.geojson"
    coverage = {"type": "Polygon", "coordinates": [region["serviceRing"]]}
    coverage_path.write_text(json.dumps(coverage, indent=2) + "\n", encoding="utf-8")
    receipt = {
        "image": IMAGE, "platform": PLATFORM, "algorithm": ALGORITHM,
        "profile": PROFILE, "profileSha256": profile_hash, "threads": args.threads,
        "pbfSha256": args.sha256.lower(), "measuredInputBounds": args.pbf_bounds,
        "region": region, "graphFiles": files, "coverageSha256": checksum(coverage_path),
    }
    receipt["networkVersion"] = "osrm-ch-" + digest(receipt)
    (directory / "graph.json").write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
    print(receipt["networkVersion"], flush=True)


def serve(args):
    directory = args.directory.resolve(strict=True)
    receipt = json.loads((directory / "graph.json").read_text(encoding="utf-8"))
    version = receipt.pop("networkVersion")
    if version != "osrm-ch-" + digest(receipt) or receipt["image"] != IMAGE:
        raise SystemExit("Graph receipt does not match the pinned OSRM build")
    if graph_files(directory) != receipt["graphFiles"]:
        raise SystemExit("Graph checksums do not match receipt")
    if checksum(directory / "coverage.geojson") != receipt["coverageSha256"]:
        raise SystemExit("Coverage polygon checksum does not match receipt")
    mount = f"type=bind,source={directory},target=/data,readonly"
    docker("run", "--detach", "--name", args.name, "--platform", PLATFORM,
           "--publish", f"127.0.0.1:{args.port}:5000", "--mount", mount, IMAGE,
           "osrm-routed", "--algorithm", ALGORITHM,
           "--max-table-size", str(receipt["region"]["maxTableCoordinates"]), "/data/region.osrm")


def trace(edge):
    return {
        "status": edge.status, "durationSeconds": edge.base_seconds, "distanceMeters": edge.base_meters,
        "reason": edge.reason,
        "snapped": [snap.coordinate for snap in edge.snaps] if edge.snaps else None,
    }


def timings(values):
    values = sorted(values)
    return {"count": len(values), "p50Ms": round(median(values), 3),
            "p95Ms": round(values[(95 * len(values) + 99) // 100 - 1], 3)}


def estimator_for_graph(args):
    receipt = json.loads((args.directory / "graph.json").read_text(encoding="utf-8"))
    version = receipt["networkVersion"]
    region = receipt["region"]
    coverage = Coverage(tuple(map(tuple, region["serviceRing"])))
    provider = Osrm(f"http://127.0.0.1:{args.port}", version, snap_meters=region["snapToleranceMeters"],
                    max_coordinates=region["maxTableCoordinates"])
    return TravelEstimator(provider, coverage), receipt


def probe(args):
    estimator, receipt = estimator_for_graph(args)
    version = receipt["networkVersion"]
    region = receipt["region"]
    a = Point(35.7798, -78.6382, "1", "raleigh")
    b = Point(35.997527777778, -78.942305555556, "1", "cameron-indoor-stadium")
    outside = Point(32.7357, -97.1081, "1", "arlington-tx")
    named_pairs = {
        "raleigh-durham": TravelPair(a, b), "durham-raleigh": TravelPair(b, a),
        "same-site": TravelPair(a, a), "outside": TravelPair(a, outside),
    }
    no_route = set()
    if region["id"].startswith("nc-southern-virginia-"):
        clipped_longitude, clipped_latitude = region.get("probeClipped", [-78.48, 37.65])
        for name, latitude, longitude in (
            ("charlotte", 35.2277, -80.8429), ("lynchburg", 37.4138, -79.1422),
            ("greenville", 35.6117, -77.3729), ("clipped", clipped_latitude, clipped_longitude),
        ):
            named_pairs[name] = TravelPair(a, Point(latitude, longitude, "1", name))
        north = Point(35.84292, -78.80794, "1", "lake-crabtree-north")
        south = Point(35.82102, -78.8214, "1", "lake-crabtree-south")
        water = Point(35.8317, -78.8072, "1", "lake-crabtree-water")
        named_pairs.update({"opposite-banks": TravelPair(north, south),
                            "opposite-banks-reverse": TravelPair(south, north),
                            "failed-snap": TravelPair(south, water)})
        if region["id"] == "nc-southern-virginia-corridor-v1":
            downtown = Point(35.994, -78.8986, "1", "downtown-durham")
            named_pairs["downtown-durham-outbound"] = TravelPair(a, downtown)
            named_pairs["downtown-durham-return"] = TravelPair(downtown, a)
            no_route.add("downtown-durham-return")
    else:
        c = Point(34.0014, -81.0348, "1", "columbia")
        d = Point(37.5416, -77.4375, "1", "richmond")
        east = Point(34.2363, -77.9491, "1", "cape-fear-east")
        west = Point(34.2364, -77.9539, "1", "cape-fear-west")
        clipped = Point(38.0, -78.50, "1", "clipped")
        offshore = Point(33.9, -77.1, "1", "offshore")
        named_pairs.update({
            "raleigh-columbia": TravelPair(a, c), "raleigh-richmond": TravelPair(a, d),
            "opposite-banks": TravelPair(east, west), "clipped": TravelPair(a, clipped),
            "failed-snap": TravelPair(a, offshore),
        })
    edges = estimator.estimate(named_pairs.values(), version)
    results = {key: trace(edge) for key, edge in zip(named_pairs, edges)}
    for key, edge in zip(named_pairs, edges):
        if edge.status == "ok":
            leg = geometry_for_estimate(estimator.provider, edge)
            results[key]["geometry"] = leg.status
            results[key]["geometryReason"] = leg.reason
            results[key]["geometryVertices"] = len(leg.geojson["coordinates"]) if leg.geojson else 0

    def measure(repetitions, *, cold):
        elapsed = []
        for _ in range(repetitions):
            roads = TravelEstimator(estimator.provider, estimator.coverage) if cold else estimator
            before = perf_counter()
            values = roads.estimate([named_pairs["raleigh-durham"], named_pairs["durham-raleigh"]], version)
            elapsed.append((perf_counter() - before) * 1000)
            if not all(item.status == "ok" for item in values):
                raise SystemExit(json.dumps({"benchmarkDiagnostics": [trace(item) for item in values]}))
        return timings(elapsed)

    report = {"networkVersion": version, "pairs": results, "cold": measure(10, cold=True),
              "warm": measure(25, cold=False)}
    print(json.dumps(report, indent=2), flush=True)
    diagnostics = {"clipped", "outside", "failed-snap"} & named_pairs.keys()
    healthy = named_pairs.keys() - diagnostics - no_route
    if not all(results[key]["status"] == results[key]["geometry"] == "ok" for key in healthy):
        raise SystemExit("An in-service route failed directed Table and Route parity")
    if not all(results[key]["status"] == "out_of_coverage" for key in diagnostics):
        raise SystemExit("A coverage or failed-snap check returned an unexpected status")
    if any(results[key]["status"] != "no_route" for key in no_route):
        raise SystemExit("A disconnected direction returned an unexpected status")
    if "opposite-banks" in results and results["opposite-banks"]["distanceMeters"] < 1500:
        raise SystemExit("Opposite-bank check did not return a road detour")


def cohort_probe(args):
    if checksum(args.evidence) != args.evidence_sha256.lower():
        raise SystemExit("Venue evidence SHA-256 does not match the pinned digest")
    estimator, receipt = estimator_for_graph(args)
    version = receipt["networkVersion"]
    evidence = json.loads(args.evidence.read_text(encoding="utf-8-sig"))
    origin = Point(35.7798, -78.6382, "1", "raleigh-probe-origin")
    named_pairs = {}
    for item in evidence["venues"]:
        venue_id = f"{item['provider']}:{item['sourceVenueId']}"
        venue = Point(item["point"]["latitude"], item["point"]["longitude"], "1", venue_id)
        named_pairs[venue_id, "outbound"] = TravelPair(origin, venue)
        named_pairs[venue_id, "return"] = TravelPair(venue, origin)
    if not named_pairs:
        raise SystemExit("No venue points in the evidence file")
    results = []
    for (venue_id, direction), edge in zip(named_pairs, estimator.estimate(named_pairs.values(), version)):
        leg = geometry_for_estimate(estimator.provider, edge)
        results.append({"venue": venue_id, "direction": direction, **trace(edge),
                        "geometry": leg.status, "geometryReason": leg.reason})
    print(json.dumps({"networkVersion": version, "pairs": results}, indent=2), flush=True)
    if any(result["status"] != "ok" or result["geometry"] != "ok" for result in results):
        raise SystemExit("One or more verified cohort venue directions failed the road and geometry probe")


def synthetic_probe(args):
    """Exercise the actual OSRM engine on the authored synthetic one-way fixture."""
    version = "synthetic-osrm-v1"
    coverage = Coverage(((-80, 34), (-77, 34), (-77, 37), (-80, 37), (-80, 34)))
    estimator = TravelEstimator(Osrm(f"http://127.0.0.1:{args.port}", version), coverage)
    a = Point(35.78, -78.639, "1", "synthetic-a")
    b = Point(35.78, -78.631, "1", "synthetic-b")
    legs = estimator.geometry([a, b, a], version)
    for leg in legs:
        print(json.dumps(trace(leg.estimate) | {"geometry": leg.status, "geometryReason": leg.reason}))
    if (any(leg.status != "ok" for leg in legs)
            or legs[1].estimate.base_meters <= legs[0].estimate.base_meters):
        raise SystemExit("Synthetic one-way graph check failed")


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    commands = cli.add_subparsers(required=True)
    builder = commands.add_parser("build")
    builder.add_argument("pbf", type=Path)
    builder.add_argument("directory", type=Path)
    builder.add_argument("--sha256", required=True)
    builder.add_argument("--pbf-bounds", required=True, type=float, nargs=4)
    builder.add_argument("--region", type=Path, default=REGION)
    builder.add_argument("--threads", type=int, choices=range(1, 17), default=4)
    builder.set_defaults(action=build)
    for name, action in (("serve", serve), ("probe", probe)):
        parser = commands.add_parser(name)
        parser.add_argument("directory", type=Path)
        parser.add_argument("--port", type=int, default=5555)
        if name == "serve":
            parser.add_argument("--name", default="scorekeeper-w4-osrm")
        parser.set_defaults(action=action)
    fixture = commands.add_parser("synthetic-probe")
    fixture.add_argument("--port", type=int, default=5556)
    fixture.set_defaults(action=synthetic_probe)
    cohort = commands.add_parser("cohort-probe")
    cohort.add_argument("directory", type=Path)
    cohort.add_argument("evidence", type=Path)
    cohort.add_argument("--evidence-sha256", required=True)
    cohort.add_argument("--port", type=int, default=5555)
    cohort.set_defaults(action=cohort_probe)
    args = cli.parse_args()
    args.action(args)


if __name__ == "__main__":
    main()
