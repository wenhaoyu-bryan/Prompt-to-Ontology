"""Local maintenance command for importing the next Retail Returns dataset."""

from argparse import ArgumentParser
import csv
from pathlib import Path
import sqlite3

from .api import service


def main():
    parser = ArgumentParser(description="Import and activate a local Retail Returns dataset.")
    parser.add_argument("source_dir", type=Path, help="Directory containing the dataset CSV and JSON files")
    args = parser.parse_args()

    try:
        dataset = service.import_dataset(args.source_dir)
    except (OSError, ValueError, KeyError, csv.Error, sqlite3.Error, OverflowError) as exc:
        parser.exit(1, f"Import failed: {exc}\n")

    print(f"Activated a Retail Returns snapshot with {len(dataset.order_lines)} order lines.")


if __name__ == "__main__":
    main()
