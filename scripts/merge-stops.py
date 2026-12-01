#!/usr/bin/env python3

import argparse
import json
import math
import re
import unicodedata
from pathlib import Path


def normalize_name(name):
    name = unicodedata.normalize("NFD", name)
    name = "".join(char for char in name if not unicodedata.combining(char))
    name = re.sub(r"^halte\s+", "", name.lower())
    name = re.sub(r"[^a-z0-9]", "", name)
    return re.sub(r"1$", "a", re.sub(r"2$", "b", name))


def clean_stop_name(name):
    return re.sub(r"^Halte\s+", "", name, flags=re.IGNORECASE).strip()


def distance_in_meters(left, right):
    lat1, lat2 = float(left["lat"]), float(right["lat"])
    lon1, lon2 = float(left["lon"]), float(right["lon"])
    mean_latitude = math.radians((lat1 + lat2) / 2)
    return math.hypot(
        (lat1 - lat2) * 111_320,
        (lon1 - lon2) * 111_320 * math.cos(mean_latitude),
    )


def find_candidate(source_stop, candidates):
    source_name = normalize_name(source_stop["nama"])
    matches = [
        (stop, distance_in_meters(source_stop, stop))
        for stop in candidates
        if normalize_name(stop["nama"]) == source_name
    ]
    matches = [match for match in matches if match[1] <= 50]
    return min(matches, key=lambda match: match[1]) if matches else None


def infer_route_code(path, route_data, override):
    route_code = override
    if route_code is None:
        filename_match = re.fullmatch(r"[a-z]+\d+", path.stem, flags=re.IGNORECASE)
        route_name = route_data.get("namarute", "")
        if not isinstance(route_name, str):
            route_name = ""
        name_match = re.match(r"\s*([a-z]+\d+)\b", route_name, flags=re.IGNORECASE)
        match = filename_match or name_match
        if not match:
            raise ValueError(
                "Could not infer a route code from the filename or namarute; "
                "provide --route-code."
            )
        route_code = match.group(0)

    route_code = route_code.strip().lower()
    if not re.fullmatch(r"[a-z][a-z0-9]*", route_code):
        raise ValueError(f"Invalid route code: {route_code!r}")
    return route_code


def main():
    repo_root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(
        description="Compare route stops and add only stops not already in halte.json."
    )
    parser.add_argument(
        "new_json",
        type=Path,
        help="Path to the new route JSON file containing datahalte",
    )
    parser.add_argument(
        "--halte",
        type=Path,
        default=repo_root / "halte.json",
        help="Path to halte.json (default: repository's halte.json)",
    )
    parser.add_argument(
        "--route-code",
        help="Transit label override (default: inferred from filename or namarute)",
    )
    parser.add_argument(
        "--write",
        action="store_true",
        help="Write the merge (default is preview only)",
    )
    args = parser.parse_args()

    halte_data = json.loads(args.halte.read_text(encoding="utf-8"))
    route_data = json.loads(args.new_json.read_text(encoding="utf-8"))
    if not isinstance(halte_data.get("halte"), list) or not isinstance(
        route_data.get("datahalte"), list
    ):
        raise ValueError("Expected halte.halte and route.datahalte to be arrays.")

    route_code = infer_route_code(args.new_json, route_data, args.route_code)
    stops = halte_data["halte"]
    existing_stops = list(stops)
    numeric_ids = [
        stop["uniqid"]
        for stop in stops
        if isinstance(stop.get("uniqid"), int)
        and not isinstance(stop["uniqid"], bool)
    ]
    next_id = max([0, *numeric_ids]) + 1
    matched = []
    deduplicated = []
    added = []
    processed_source_stops = []

    for source_stop in route_data["datahalte"]:
        if find_candidate(source_stop, processed_source_stops):
            deduplicated.append(source_stop["nama"])
            continue
        processed_source_stops.append(source_stop)

        candidate = find_candidate(source_stop, existing_stops)
        if candidate:
            stop, distance = candidate
            if not isinstance(stop.get("transit"), list):
                stop["transit"] = []
            if route_code not in stop["transit"]:
                stop["transit"].append(route_code)
            matched.append(
                {
                    "name": source_stop["nama"],
                    "existingName": stop["nama"],
                    "distanceMeters": round(distance, 1),
                }
            )
            continue

        new_stop = dict(source_stop)
        new_stop.pop("idkoridordetil", None)
        new_stop["nama"] = clean_stop_name(new_stop["nama"])
        new_stop["uniqid"] = next_id
        next_id += 1
        new_stop["transit"] = [route_code]
        stops.append(new_stop)
        added.append(new_stop)

    print(
        json.dumps(
            {
                "routeCode": route_code,
                "matched": len(matched),
                "deduplicated": len(deduplicated),
                "added": len(added),
                "matches": matched,
                "duplicateSourceStops": deduplicated,
                "newStops": [
                    {"uniqid": stop["uniqid"], "nama": stop["nama"]}
                    for stop in added
                ],
                "written": args.write,
            },
            ensure_ascii=False,
            indent=2,
        )
    )

    if args.write:
        output = json.dumps(halte_data, ensure_ascii=False, indent=2)
        output = re.sub(
            r'"transit": \[\n\s+((?:"[^"\n]*"(?:,\n\s+"[^"\n]*")*)?)\n\s+\]',
            lambda match: '"transit": ['
            + re.sub(r"\n\s+", " ", match.group(1))
            + "]",
            output,
        )
        args.halte.write_text(output + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
