"""textstats: tiny text statistics utility.

    python3 textstats.py [FILE]      # prints the number of words in FILE (or standard input)
"""
import sys


def word_count(text: str) -> int:
    """Number of words in text."""
    return len(text.split())


def main(argv) -> int:
    if len(argv) > 1:
        print("usage: textstats.py [FILE]", file=sys.stderr)
        return 2
    text = open(argv[0], encoding="utf-8").read() if argv else sys.stdin.read()
    print(word_count(text))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
