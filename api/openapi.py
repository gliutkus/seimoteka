"""Print the API's OpenAPI schema, from which the web app's types are made:

uv run --group api python -m api.openapi > web/openapi.json
(cd web && npm run types)
"""

import json

from .app import app

if __name__ == "__main__":
    print(json.dumps(app.openapi(), ensure_ascii=False, indent=2))
