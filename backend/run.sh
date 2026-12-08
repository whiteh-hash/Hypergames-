#!/usr/bin/env bash
# Arranca el backend de HiperGames (Termux / Linux / macOS).
#   bash run.sh            -> puerto 8765 por defecto
#   HIPERGAMES_PORT=9000 bash run.sh
cd "$(dirname "$0")" || exit 1
export HIPERGAMES_PORT="${HIPERGAMES_PORT:-8765}"
echo "Iniciando backend en 127.0.0.1:${HIPERGAMES_PORT}..."
python -m uvicorn hipergames.main:app --host 127.0.0.1 --port "${HIPERGAMES_PORT}"
