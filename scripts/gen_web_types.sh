#!/usr/bin/env bash
# Dump the FastAPI OpenAPI schema and regenerate the frontend TS types.
# Run from the repo root. Used both to (re)generate and as a CI drift check:
#   ./scripts/gen_web_types.sh && git diff --exit-code frontend/src/api/schema.d.ts
set -euo pipefail
uv run python -c "import json; from quant.web.app import app; print(json.dumps(app.openapi()))" > openapi.json
( cd frontend && npm run gen:types )
rm -f openapi.json
