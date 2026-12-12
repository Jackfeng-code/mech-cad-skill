"""Look up metric standards and documented interfaces for commodity parts."""
import argparse
from decimal import Decimal, InvalidOperation
import json
from pathlib import Path
import sys


DATA = Path(__file__).resolve().parents[1] / "data" / "standards.json"


def positive_decimal(text):
    try:
        value = Decimal(text)
    except InvalidOperation:
        raise ValueError(f"Expected a positive number: {text!r}") from None
    if not value.is_finite() or value <= 0:
        raise ValueError(f"Expected a positive number: {text!r}")
    return value


def metric_size(text):
    size = text.strip().upper()
    if not size.startswith("M"):
        raise ValueError(f"Expected a metric thread size such as M3: {text!r}")
    return size


def table_row(rows, key):
    try:
        return rows[key]
    except KeyError:
        raise ValueError(f"{key!r} is not tabulated. Available: {', '.join(rows)}") from None


def metadata(table, std=None):
    result = {"source": table["source"], "notes": table.get("notes", [])}
    if std is None:
        result["standards"] = table["standards"]
    else:
        result["standard"] = table["standards"][std]
    return result


def fastener(data, args):
    table = data[args.type]
    size = metric_size(args.size)
    row = table_row(table["rows"], size)
    if args.std == "iso" and size not in table.get("iso_sizes", table["rows"]):
        raise ValueError(f"{size} has no ISO comparison in {table['source']}")
    return {**metadata(table, args.std), "size": size, "type": args.type, "dimensions": row}


def counterbore(table, row, std):
    common = {"through_diameter_mm": row["through_diameter_mm"]}
    gbt = {**common, "counterbore_diameter_mm": row["gbt_diameter_mm"],
           "depth_mm": row["gbt_depth_mm"], "tolerance_band": row["gbt_tolerance"]}
    din = {**common, "counterbore_diameter_mm": row["iso_diameter_mm"],
           "reference_depth_mm": row["iso_reference_depth_mm"]}
    return {"dimensions": gbt if std == "gbt" else din,
            "standard_diff": {table["standards"]["gbt"]: gbt, table["standards"]["iso"]: din}}


def hole(data, args):
    if args.kind != "clearance" and args.series != "medium":
        raise ValueError("Fine and coarse series are tabulated for clearance holes only")
    table = data[args.kind]
    size = metric_size(args.size)
    row = table_row(table["rows"], size)
    result = {**metadata(table, args.std), "size": size, "kind": args.kind}
    if args.kind == "clearance":
        return {**result, "series": args.series, "dimensions": {"diameter_mm": row[args.series]}}
    if args.kind == "counterbore":
        return {**result, **counterbore(table, row, args.std)}
    result["related_standards"] = table["related_standards"]
    if args.std == "iso":
        return {**result, "reference_only": True, "dimensions": None}
    return {**result, "dimensions": row}


def bearing(table, args):
    key = args.code_or_id.strip().upper()
    rows = table["rows"]
    if key in rows:
        matches = {key: rows[key]}
    else:
        try:
            bore = positive_decimal(key)
        except ValueError:
            raise ValueError(f"Bearing code {key!r} is not tabulated in {table['source']}") from None
        matches = {code: row for code, row in rows.items() if row["bore_mm"] == bore}
        if not matches:
            raise ValueError(f"Bearing code or bore {key!r} is not tabulated in {table['source']}")
    info = metadata(table)
    return {"query": key, "source": info["source"], "notes": info["notes"], "matches": [
        {"code": code, **row, "standards": info["standards"] if row["is_standard"] else {}}
        for code, row in matches.items()]}


def pin(data, args):
    table = data[args.type]
    diameter = positive_decimal(args.dia)
    key = next((size for size in table["rows"] if diameter == Decimal(size)), args.dia)
    row = table_row(table["rows"], key)
    return {**metadata(table, args.std), "type": args.type, "nominal_diameter_mm": float(diameter), "dimensions": row}


def insert(table, args):
    vendor = table["vendors"][args.vendor]
    size = metric_size(args.size)
    return {"source": table["source"], "notes": [*table["notes"], *vendor.get("notes", [])],
            "size": size, "vendor": vendor["name"], "is_standard": table["is_standard"],
            "variants": table_row(vendor["rows"], size)}


def actuator(rows, args):
    if args.list:
        return {"models": sorted(rows)}
    model = args.model.strip().upper()
    return {"model": model, **table_row(rows, model)}


def fit(table, args):
    nominal = positive_decimal(args.nominal_mm)
    for band in table["bands"]:
        low, high = band["lower_mm"], band["upper_mm"]
        if (nominal > low or band["lower_inclusive"] and nominal == low) and nominal <= high:
            break
    else:
        raise ValueError("Nominal diameter is outside the tabulated range of 1 to 120 mm")

    hole_limits = band["deviations_um"][args.hole]
    shaft_limits = band["deviations_um"][args.shaft]
    cmin, cmax = hole_limits[0] - shaft_limits[1], hole_limits[1] - shaft_limits[0]
    fit_type = "clearance" if cmin >= 0 else "interference" if cmax <= 0 else "transition"
    return {**metadata(table), "nominal_mm": float(nominal),
            "size_band_mm": {"lower": low, "upper": high, "lower_inclusive": band["lower_inclusive"]},
            "hole": {"grade": args.hole, "deviations_um": hole_limits,
                     "limits_mm": [float(nominal + Decimal(value) / 1000) for value in hole_limits]},
            "shaft": {"grade": args.shaft, "deviations_um": shaft_limits,
                      "limits_mm": [float(nominal + Decimal(value) / 1000) for value in shaft_limits]},
            "Cmin": cmin / 1000, "Cmax": cmax / 1000, "clearance_unit": "mm", "fit_type": fit_type,
            "line_to_line_possible": cmin <= 0 <= cmax}


def arguments(argv):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="print structured JSON")
    commands = parser.add_subparsers(dest="command", required=True)
    fastener_cmd = commands.add_parser("fastener", help="screws, nuts and washers")
    fastener_cmd.add_argument("size")
    fastener_cmd.add_argument("--type", choices=("shcs", "bhcs", "fhcs", "nut", "washer"), default="shcs")
    fastener_cmd.add_argument("--std", choices=("gbt", "iso"), default="gbt")
    hole_cmd = commands.add_parser("hole", help="clearance holes and seats for cap or flat-head screws")
    hole_cmd.add_argument("size")
    hole_cmd.add_argument("--kind", choices=("clearance", "counterbore", "countersink"), default="clearance")
    hole_cmd.add_argument("--series", choices=("fine", "medium", "coarse"), default="medium")
    hole_cmd.add_argument("--std", choices=("gbt", "iso"), default="gbt")
    commands.add_parser("bearing", help="deep-groove ball bearing code or bore in mm").add_argument("code_or_id")
    pin_cmd = commands.add_parser("pin", help="parallel dowel pins")
    pin_cmd.add_argument("dia", help="nominal diameter in mm")
    pin_cmd.add_argument("--type", choices=("unhardened", "hardened"), default="unhardened")
    pin_cmd.add_argument("--std", choices=("gbt", "iso"), default=None)
    insert_cmd = commands.add_parser("insert", help="supplier heat-set insert references")
    insert_cmd.add_argument("size")
    insert_cmd.add_argument("--vendor", choices=("ruthex", "cnc_kitchen", "generic"), default="generic")
    actuator_cmd = commands.add_parser("actuator", help="servo and stepper mounting interfaces")
    actuator_cmd.set_defaults(data_key="actuators")
    actuator_query = actuator_cmd.add_mutually_exclusive_group(required=True)
    actuator_query.add_argument("model", nargs="?", help="model ID, such as MG996R")
    actuator_query.add_argument("--list", action="store_true", help="list catalog model IDs")
    fit_cmd = commands.add_parser("fit", help="limit dimensions and diametral clearance")
    fit_cmd.add_argument("nominal_mm")
    fit_cmd.add_argument("--hole", required=True, choices=("H7", "H13"))
    fit_cmd.add_argument("--shaft", required=True, choices=("g6", "h6", "k6", "p6", "m6", "h8"))
    for command in commands.choices.values():
        command.add_argument("--json", action="store_true", default=argparse.SUPPRESS,
                             help="print structured JSON")
    return parser.parse_args(argv)


def display(value, indent=""):
    for key, item in value.items():
        label = key.replace("_", " ")
        if isinstance(item, dict):
            print(f"{indent}{label}")
            display(item, indent + "  ")
        elif isinstance(item, list) and item and isinstance(item[0], dict):
            print(f"{indent}{label}")
            for index, row in enumerate(item, 1):
                print(f"{indent}  {index}.")
                display(row, indent + "    ")
        else:
            print(f"{indent}{label}: {item if item is not None else 'unlisted'}")


def main(argv=None):
    args = arguments(argv)
    try:
        database = json.loads(DATA.read_text(encoding="utf-8"))
        lookups = {"fastener": fastener, "hole": hole, "bearing": bearing,
                   "pin": pin, "insert": insert, "actuator": actuator, "fit": fit}
        values = lookups[args.command](database[getattr(args, "data_key", args.command)], args)
    except (OSError, ValueError) as exc:
        if args.json:
            print(json.dumps({"schema_version": 1, "query_type": args.command, "error": str(exc)}))
        else:
            print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps({"schema_version": database["schema_version"], "query_type": args.command, **values},
                         ensure_ascii=True, indent=2, allow_nan=False))
    else:
        print(args.command.title())
        display(values, "  ")
    return 0


if __name__ == "__main__":
    sys.exit(main())
