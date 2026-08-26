"""Command-line validation for REPLICA JSONL traces."""

import argparse

from .schema import validate_jsonl


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("trace")
    options = parser.parse_args()
    print(f"validated {validate_jsonl(options.trace)} events")
