#!/bin/zsh
# 双击这个就能打开
cd "$(dirname "$0")"
PY="$HOME/.local/bin/python3.13"; [ -x "$PY" ] || PY=python3
exec "$PY" -I app.py
