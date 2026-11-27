"""Opt-in GPT evaluation for the curated Korean passages."""

import argparse
import json
import logging
from pathlib import Path

from dotenv import load_dotenv

from server.korean_analysis import ReaderError, analyze, evaluate, model_name

FIXTURES = Path(__file__).resolve().parents[1] / "tests/fixtures/korean_passages.json"
ANSWER_FIXTURES = FIXTURES.with_name("korean_answers.json")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cases", metavar="CASE", nargs="*", help="Fixture IDs (all by default).")
    parser.add_argument("--answers", action="store_true", help="Evaluate reviewed typed answers instead of passages.")
    parser.add_argument("--list", action="store_true", help="List fixture IDs without using the API.")
    args = parser.parse_args()
    fixture_path = ANSWER_FIXTURES if args.answers else FIXTURES
    cases = {case["id"]: case for case in json.loads(fixture_path.read_text())}
    if args.list:
        print("\n".join(cases))
        return 0
    if unknown := set(args.cases) - cases.keys():
        parser.error(f"Unknown cases: {', '.join(sorted(unknown))}")
    load_dotenv()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    model = model_name()
    failures = 0
    for name in args.cases or cases:
        case = cases[name]
        try:
            if args.answers:
                print(f"\n{name} ({model})\nExpected: {case['correct']}\n{case['look_for']}\n{case['answer']}", flush=True)
                result = evaluate(case["exercise"], case["answer"])
                failures += result.correct != case["correct"]
            else:
                print(f"\n{name} ({model})\nLook for: {case['look_for']}\n{case['text']}", flush=True)
                result = analyze(case["text"], [], model=model)
        except ReaderError as exc:
            print(exc)
            failures += 1
            continue
        print(result.model_dump_json(indent=2))
    return int(bool(failures))


if __name__ == "__main__":
    raise SystemExit(main())
