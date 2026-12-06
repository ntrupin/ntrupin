"""Validate the versioned Korean datasets and write a transactional PostgreSQL seed."""

import argparse
import json
from pathlib import Path
import re
import unicodedata

DATA = Path(__file__).resolve().parents[1] / "data" / "korean"
COLUMNS = (
    "id", "kind", "korean", "english", "category", "level", "priority_rank",
    "frequency_rank", "usage_note", "examples", "source",
)
EXPRESSION_CATEGORIES = {"grammar", "phrase", "conversation"}
BORI_SOURCES = {"grammar", "phrases"}


def _text(value):
    return (isinstance(value, str) and bool(value.strip()) and value == value.strip()
            and "\0" not in value and value == unicodedata.normalize("NFC", value))


def _positive(value):
    return type(value) is int and 0 < value <= 2147483647


def load(directory=DATA):
    records = []
    ids = set()
    ranks = set()
    for kind, filename in (("vocabulary", "vocabulary.json"), ("expression", "expressions.json")):
        rows = json.loads((directory / filename).read_text(encoding="utf-8"))
        if not isinstance(rows, list) or not rows:
            raise ValueError(f"{filename}: expected a nonempty array of items")
        for position, item in enumerate(rows, 1):
            location = f"{filename}, item {position}"
            if not isinstance(item, dict) or set(item) != set(COLUMNS) or item["kind"] != kind:
                raise ValueError(f"{location}: invalid fields or item kind")
            if not all(_text(item[key]) for key in ("id", "korean", "english", "category")):
                raise ValueError(f"{location}: missing or invalid text")
            ident = item["id"]
            location = f"{location} ({ident})"
            if ident in ids or len(ident) > 160:
                raise ValueError(f"{location}: duplicate or invalid item ID")
            rank = item["priority_rank"]
            if not _positive(rank) or (kind, rank) in ranks:
                raise ValueError(f"{location}: duplicate or invalid priority rank")
            if kind == "vocabulary" and item["level"] not in ("A", "B", "C"):
                raise ValueError(f"{location}: invalid vocabulary level")
            if kind == "expression" and (item["category"] not in EXPRESSION_CATEGORIES
                                         or (item["level"] is not None and not _text(item["level"]))):
                raise ValueError(f"{location}: invalid expression category or level")
            if item["usage_note"] is not None and not _text(item["usage_note"]):
                raise ValueError(f"{location}: invalid usage note")
            if not isinstance(item["examples"], list) or not 1 <= len(item["examples"]) <= 2:
                raise ValueError(f"{location}: expected one or two examples")
            if any(not isinstance(example, dict) or set(example) != {"korean", "english"}
                   or not all(_text(value) for value in example.values())
                   for example in item["examples"]):
                raise ValueError(f"{location}: invalid bilingual example")
            source = item["source"]
            if not isinstance(source, dict) or not all(_text(source.get(key)) for key in ("name", "url", "license")):
                raise ValueError(f"{location}: missing provenance")
            if item["frequency_rank"] is not None and (
                not _positive(item["frequency_rank"]) or not _text(source.get("frequency_basis"))
            ):
                raise ValueError(f"{location}: measured rank must have a source")
            if "prevalence_count" in source:
                count = source["prevalence_count"]
                if (kind != "expression" or not _positive(count) or not item["frequency_rank"]
                        or not _text(source.get("prevalence_display"))
                        or not _text(source.get("prevalence_source"))):
                    raise ValueError(f"{location}: invalid clip prevalence")
            ids.add(ident)
            ranks.add((kind, rank))
            records.append(item)
    return records


def apply_bori(items, matches):
    """Attach optional private clip statistics to existing expression IDs."""
    expressions = {item["id"]: item for item in items if item["kind"] == "expression"}
    if not isinstance(matches, dict) or not matches or set(matches) - expressions.keys():
        raise ValueError("Bori matches must reference existing expression IDs.")
    for item_id, row in matches.items():
        if (not isinstance(row, dict) or row.get("table") not in BORI_SOURCES
                or not _positive(row.get("rank")) or not _positive(row.get("clips"))
                or not _text(row.get("display"))):
            raise ValueError(f"{item_id}: invalid Bori clip statistics.")
        display = re.fullmatch(r"(?:about )?([0-9,]+)\+?", row["display"])
        if not display or display[1].replace(",", "") != str(row["clips"]):
            raise ValueError(f"{item_id}: Bori clip label does not match the count.")

    ranks = {count: rank for rank, count in enumerate(
        sorted({row["clips"] for row in matches.values()}, reverse=True), 1
    )}
    for item_id, row in matches.items():
        item = expressions[item_id]
        item["frequency_rank"] = ranks[row["clips"]]
        item["source"].update(
            frequency_basis="Bori conversational clips", bori_rank=row["rank"],
            prevalence_count=row["clips"], prevalence_display=row["display"],
            prevalence_source=f"https://bori-language.app/korean/{row['table']}",
        )


def _literal(value):
    if value is None:
        return "null"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, (list, dict)):
        value = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    return "'" + value.replace("'", "''") + "'"


def import_sql(records):
    yield "-- Generated by scripts/seed_korean.py. See docs/korean-study.md for attribution."
    yield "begin;"
    yield "set local standard_conforming_strings = on;"
    for start in range(0, len(records), 300):
        rows = ",\n".join(
            "(" + ", ".join(_literal(item[column]) for column in COLUMNS) + ")"
            for item in records[start:start + 300]
        )
        updates = ", ".join(f"{column} = excluded.{column}" for column in COLUMNS[1:])
        yield (f"insert into public.korean_items ({', '.join(COLUMNS)}) values\n"
               f"{rows}\non conflict (id) do update set {updates};")
    yield "commit;"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, help="Write SQL to this file. Omit to validate only.")
    parser.add_argument("--kind", choices=("vocabulary", "expression"), help="Seed one kind only.")
    parser.add_argument("--bori", type=Path, help="Optional private Bori matches JSON file.")
    args = parser.parse_args()
    try:
        records = load()
        if args.bori:
            apply_bori(records, json.loads(args.bori.read_text(encoding="utf-8")))
    except (OSError, ValueError, TypeError) as exc:
        parser.error(str(exc))
    if args.kind:
        records = [item for item in records if item["kind"] == args.kind]
    if args.output:
        args.output.write_text("\n".join(import_sql(records)) + "\n", encoding="utf-8")
    print(f"Validated {len(records):,} Korean study items.")


if __name__ == "__main__":
    main()
