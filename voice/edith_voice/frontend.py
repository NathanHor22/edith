"""One React bundle, with a route-specific stylesheet on the two FastAPI mounts."""
from html import escape
from pathlib import Path

from fastapi import HTTPException
from fastapi.responses import FileResponse, HTMLResponse

WEB = Path(__file__).with_name("web") / "dist"
PRIVATE = {
    "Cache-Control": "no-store",
    "Content-Security-Policy": "default-src 'none'; style-src 'self'; script-src 'self'; media-src blob:; "
                               "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
    "Permissions-Policy": "microphone=(), camera=()",
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
}


def app_page(name, title):
    if not (WEB / f"{name}.css").is_file() or not (WEB / "live.js").is_file():
        raise HTTPException(503, "Run npm ci and npm run build in frontend.")
    return HTMLResponse(f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Edith · {escape(title)}</title><link rel="stylesheet" href="{name}.css">
<script src="live.js" defer></script></head><body><div id="root"></div></body></html>""", headers=PRIVATE)


def install_frontend(router, views):
    # Only register explicitly enabled pages. The pilot owns the fleet API.
    def register(name, title):
        css = WEB / f"{name}.css"

        @router.get(f"/{name}", include_in_schema=False)
        def page():
            return app_page(name, title)

        @router.get(f"/{name}.css", include_in_schema=False)
        def styles():
            return FileResponse(css, media_type="text/css", headers=PRIVATE)

    for name, title in views.items():
        register(name, title)

    @router.get("/live.js", include_in_schema=False)
    def script():
        return FileResponse(WEB / "live.js", media_type="text/javascript", headers=PRIVATE)
