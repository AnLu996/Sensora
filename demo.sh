#!/usr/bin/env bash
# Levanta la demo completa. Uso:
#   ./demo.sh          con la nube desplegada
#   ./demo.sh local    sin nube (respaldo si falla internet o AWS)
#   ./demo.sh stop     apaga todo
set -euo pipefail
cd "$(dirname "$0")"

if [ "${1:-}" = "stop" ]; then
  docker rm -f campuspulse-frontend >/dev/null 2>&1 || true
  docker compose down
  exit 0
fi

# Para usar otra cuenta: API_GATEWAY_URL=https://... ./demo.sh (y su clave en .env)
export API_GATEWAY_URL=${API_GATEWAY_URL:-https://01sbh03cg5.execute-api.us-east-1.amazonaws.com}
[ "${1:-}" = "local" ] && export API_GATEWAY_URL=

# Arranque limpio.
docker compose down
docker compose up -d --build

# El frontend pide Node 22, por eso corre en un contenedor.
docker rm -f campuspulse-frontend >/dev/null 2>&1 || true
docker run -d --name campuspulse-frontend --network host -u "$(id -u):$(id -g)" -e HOME=/tmp \
  -v "$PWD/frontend:/app" -w /app node:22 \
  sh -c '[ -x node_modules/.bin/vite ] || npm install --no-package-lock --no-audit --no-fund; exec npx vite --port 5173 --strictPort'

if [ ! -x .venv/bin/python ]; then
  python3 -m venv .venv
  .venv/bin/pip install -q paho-mqtt==2.1.0 pydantic==2.9.2 pydantic-settings==2.6.1 python-dotenv==1.0.1
fi

echo
echo "Dashboard: http://localhost:5173   (Ctrl+C detiene solo el simulador)"
echo
exec env -u PYTHONPATH .venv/bin/python -m edge.simulator --buildings 3 --rooms 4
