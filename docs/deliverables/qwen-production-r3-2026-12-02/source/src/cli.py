import argparse
import json
import sys

from src.wordcount import count_words


def build_parser():
    parser = argparse.ArgumentParser(prog="python -m src.cli")
    parser.add_argument("text")
    parser.add_argument("--json", action="store_true", dest="as_json")
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    count = count_words(args.text)
    if args.as_json:
        print(json.dumps({"count": count}))
    else:
        print(count)
    return 0


if __name__ == "__main__":
    sys.exit(main())
