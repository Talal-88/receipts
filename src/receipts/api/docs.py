"""The page at /docs, which lists the endpoints and can also call them."""

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

router = APIRouter()

# Swagger UI comes from a public server. As it could approve a refund, the browser checks that it is
# exactly this version, and does not run anything else in its place.
SWAGGER_UI = "https://cdn.jsdelivr.net/npm/swagger-ui-dist@5.36.0"
PAGE = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>Receipts API</title>
<link rel="stylesheet" href="{SWAGGER_UI}/swagger-ui.css" crossorigin="anonymous"
  integrity="sha256-frn1oSXkvJs/C3GGm2bRo9fFAfly9T1E75HCrmxb2l4=">
</head>
<body>
<div id="docs"></div>
<script src="{SWAGGER_UI}/swagger-ui-bundle.js" crossorigin="anonymous"
  integrity="sha256-sWTFoiU15A2uCMACcWdKZ+Q37BlQmMVfzt+P+sesPIg="></script>
<script>SwaggerUIBundle({{url: "/openapi.json", dom_id: "#docs"}})</script>
</body>
</html>
"""


@router.get("/docs", include_in_schema=False)
def docs() -> HTMLResponse:
    return HTMLResponse(PAGE)
