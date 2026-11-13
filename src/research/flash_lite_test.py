"""Separately authorized one-shot synthetic Gemini 3.5 Flash-Lite test."""

from pathlib import Path
import sys

from .model_test import FLASH_LITE_PROFILE, main as smoke_main

ROOT = Path(__file__).resolve().parents[2]


def main(argv=None):
    return smoke_main(argv, profile=FLASH_LITE_PROFILE, root=ROOT)


if __name__ == "__main__":
    sys.exit(main())
