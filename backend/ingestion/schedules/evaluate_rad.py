"""Run one explicitly requested provider evaluation without publishing a catalog."""

import argparse
from collections import Counter
from datetime import date, datetime, timezone
import sys

from .partition import Partition, retrieve, stamp
from .rad import CBBDGames, CFBDGames, EvaluationRequestError, evaluation_transport
from .storage import encode


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--provider", required=True, choices=("cfbd", "cbbd"))
    parser.add_argument("--season", required=True)
    parser.add_argument("--phase", required=True, choices=("preseason", "regular", "postseason"))
    parser.add_argument("--from", dest="start", type=date.fromisoformat, required=True)
    parser.add_argument("--until", type=date.fromisoformat, required=True)
    parser.add_argument("--week", type=int, help="use CFBD's explicit weekly schedule operation")
    args = parser.parse_args()
    football = args.provider == "cfbd"
    if args.week is not None and not football:
        parser.error("--week is only supported for CFBD")
    sport, competition = ("football", "ncaa-fbs") if football else ("basketball", "ncaa-mbb")
    try:
        scope = Partition(competition, args.season, args.phase, args.start, args.until)
        transport = evaluation_transport(sport)
        provider = CFBDGames(transport) if football else CBBDGames(transport)
        finding = (provider.evaluate_week(scope, week=args.week) if args.week is not None
                   else retrieve(provider, scope, max_requests=12))
        statuses = Counter(event["gameStatus"] for event in finding.events)
        confidence = Counter(event["timeConfidence"] for event in finding.events)
        print(encode({
            "provider": provider.source_id, "adapterVersion": provider.asset_version,
            "scope": scope.as_dict(), "requestedWeek": args.week,
            "retrievedAt": stamp(datetime.now(timezone.utc)), "status": finding.status,
            "received": len(finding.events), "statusCounts": statuses, "timeConfidenceCounts": confidence,
            "uniqueVenueReferences": len({v["externalId"] for event in finding.events if (v := event.get("venue"))}),
            "warnings": finding.warnings,
        }))
        return 0 if finding.status == "complete" else 1
    except EvaluationRequestError as error:
        print(encode({"provider": args.provider, "httpStatus": error.status,
                      "retryAfter": error.retry_after, "status": "failed"}), file=sys.stderr)
        return 1
    except ValueError as error:
        if str(error).startswith("Configure "):
            print(encode({"provider": args.provider, "status": "credential_unavailable",
                          "message": str(error)}), file=sys.stderr)
        else:
            message = "Invalid scope, response shape, or request budget"
            print(encode({"provider": args.provider, "status": "invalid", "message": message}), file=sys.stderr)
        return 2
    except (OSError, KeyError, TypeError):
        print(encode({"provider": args.provider, "status": "failed"}), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
