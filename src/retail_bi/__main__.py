"""Command line: `python -m retail_bi run` reproduces every result."""

import argparse
import logging
import sys

from retail_bi.config import Settings
from retail_bi.data import DataError
from retail_bi.pipeline import run


def main() -> int:
    """Parse the command and run it. Expected errors end with a message, not a traceback."""
    parser = argparse.ArgumentParser(prog="retail_bi", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("run", help="build the warehouse, the analysis, the charts and the files")
    parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("matplotlib").setLevel(logging.WARNING)
    try:
        return 0 if run(Settings()) else 1
    except (DataError, OSError) as error:
        logging.error("%s", error)
        return 1


if __name__ == "__main__":
    sys.exit(main())
