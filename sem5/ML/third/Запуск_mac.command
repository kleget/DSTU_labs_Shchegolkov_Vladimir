#!/bin/bash
cd "$(dirname "$0")" || exit 1

has_dependencies() {
    "$1" -c 'import numpy, pandas, matplotlib, networkx, sklearn' >/dev/null 2>&1
}

if has_dependencies .venv/bin/python; then
    python=.venv/bin/python
elif has_dependencies ../../../.venv/bin/python; then
    python=../../../.venv/bin/python
elif has_dependencies python3; then
    python=python3
else
    echo "Устанавливаю зависимости для лабораторной в .venv"
    if [[ ! -x .venv/bin/python ]]; then
        python3 -m venv .venv || exit 1
    fi
    python=.venv/bin/python
    "$python" -m pip install -r requirements.txt || exit 1
fi

exec "$python" main.py "$@"
