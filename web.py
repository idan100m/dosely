# The online version of Trufati: the Flet app as a web page, plus the API, on one address.
#   /          the app
#   /api/docs  the API's docs
import os
import threading
from contextlib import asynccontextmanager
from pathlib import Path

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse
from flet_web import fastapi as flet_fastapi

from server.main import app as api

# The app's screens call the API and wait for the answer. If both ran in the same
# loop, the API could never answer, because the loop would be busy waiting.
# So the API also runs in its own thread, on a port that only this machine can reach.
INNER_PORT = 8000
os.environ["API_URL"] = f"http://127.0.0.1:{INNER_PORT}"

from app.main import main  # noqa: E402  (it reads API_URL, so it comes after it)


@asynccontextmanager
async def lifespan(_):
    # Runs once when the server starts, and again (after yield) when it stops.
    threading.Thread(
        target=uvicorn.run, args=(api,),
        kwargs={"host": "127.0.0.1", "port": INNER_PORT, "log_config": None},
        daemon=True,  # stop together with the main program
    ).start()
    await flet_fastapi.app_manager.start()
    yield
    await flet_fastapi.app_manager.shutdown()


app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)

# The server can't see the visitor's time zone, but their browser knows it.
# This tiny page adds it to the address and opens the app.
ADD_TIMEZONE = """<!DOCTYPE html><title>Trufati</title><script>
const tz = Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";
location.replace("/?tz=" + encodeURIComponent(tz));
</script>"""


@app.middleware("http")
async def add_timezone(request: Request, call_next):
    if request.method == "GET" and request.url.path == "/" and "tz" not in request.query_params:
        return HTMLResponse(ADD_TIMEZONE)
    return await call_next(request)


@app.get("/health")
def health():
    # The host asks this to know that the app is up.
    return {"status": "ok"}


app.mount("/api", api)
app.mount("/", flet_fastapi.app(
    main,
    app_name="Trufati",
    app_description="Keep your medicines, reminders and expiry dates in one place.",
    # Our pictures, the browser tab icon and the logo that shows while the app loads.
    assets_dir=str(Path(__file__).parent / "app" / "assets"),
    session_timeout_seconds=300,  # forget a visitor 5 minutes after they close the tab
))
