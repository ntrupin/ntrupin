"""Convert NIKL's official learner list into an idempotent PostgreSQL import."""

import argparse
from collections import Counter
import csv
from hashlib import sha256
from io import StringIO
from pathlib import Path
import re
import ssl
from unicodedata import normalize
from urllib.request import urlopen

import certifi

SOURCE_URL = "https://www.korean.go.kr/front_eng/down/down_02V.do?etc_seq=71"
DOWNLOAD_URL = (
    "https://www.korean.go.kr/common/download.do"
    "?c_file_name=b73a8438-4713-4436-8481-ec26fd0dce2a_0.txt&file_path=etcData&o_file_name=vocabulary.txt"
)
CHECKSUM = "3b49681f05d6a7490c13da2a2847e433effdf65da409fd295792d6ee33685064"
COLUMNS = ("source_id", "source_headword", "headword", "homonym", "part_of_speech",
           "source_hint", "level", "frequency_rank")


def parse_list(raw):
    reader = csv.reader(StringIO(raw.decode("cp949")), delimiter="\t", quoting=csv.QUOTE_NONE)
    if next(reader, None) != ["순위", "단어", "품사", "풀이", "등급"]:
        raise ValueError("Unexpected NIKL vocabulary columns.")
    records = []
    for row in reader:
        if not row:
            continue
        rank, spelling, part, hint, level = row
        spelling = normalize("NFC", spelling.strip())
        stem, homonym = re.fullmatch(r"(.+?)([0-9]+)?", spelling).groups()
        records.append(dict(zip(COLUMNS, (
            f"{spelling}/{part}", spelling, stem, homonym, part, hint.strip(), level, int(rank) if rank else None,
        ))))
    return records


def _literal(value):
    if value is None:
        return "null"
    if isinstance(value, int):
        return str(value)
    return "'" + value.replace("'", "''") + "'"


def import_sql(records):
    yield "-- National Institute of Korean Language, 한국어 학습용 어휘 목록 (2003), KOGL Type 1."
    yield f"-- Source {SOURCE_URL}"
    yield "-- Adapted to structured fields. Source ranks and levels are retained separately."
    yield "begin;"
    yield "set local standard_conforming_strings = on;"
    for start in range(0, len(records), 300):
        values = ",\n".join("(" + ", ".join(_literal(record[column]) for column in COLUMNS) + ")"
                            for record in records[start:start + 300])
        updates = ", ".join(f"{column} = excluded.{column}" for column in COLUMNS[1:])
        yield (f"insert into public.korean_vocabulary_catalog ({', '.join(COLUMNS)}) values\n"
               f"{values}\non conflict (source_id) do update set {updates};")
    yield "commit;"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, help="Use a local copy of NIKL's official text download.")
    parser.add_argument("--output", type=Path, required=True, help="Write the import transaction as UTF-8 SQL.")
    args = parser.parse_args()
    if args.source:
        raw = args.source.read_bytes()
    else:
        with urlopen(DOWNLOAD_URL, timeout=30, context=ssl.create_default_context(cafile=certifi.where())) as download:
            raw = download.read(500_000)
    if sha256(raw).hexdigest() != CHECKSUM:
        parser.error("The download differs from the reviewed NIKL release.")
    records = parse_list(raw)
    if (len({row["source_id"] for row in records}) != 5965
            or Counter(row["level"] for row in records) != {"A": 982, "B": 2111, "C": 2872}):
        parser.error("Unexpected source entry or level count.")
    args.output.write_text("\n".join(import_sql(records)) + "\n", encoding="utf-8")
    print(f"Wrote {len(records):,} entries to {args.output}")


if __name__ == "__main__":
    main()
