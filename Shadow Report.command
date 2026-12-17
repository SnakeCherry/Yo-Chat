#!/bin/zsh
cd -- "${0:A:h}" || exit 1
exec ../freefall/.venv/bin/python -B live.py
