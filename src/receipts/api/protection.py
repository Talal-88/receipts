"""Keeps other websites away from the API.

The API has no login. It only listens on this computer, but this computer also has a browser, and
any page that is open in it can send requests here. Without this, one could approve a refund.
"""

from collections.abc import Awaitable, Callable

from fastapi import FastAPI, Request, Response
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import JSONResponse
from starlette.datastructures import Headers

# A page could point its own domain at 127.0.0.1 to pass for one of ours (DNS rebinding), but then
# its requests are still addressed to that domain.
LOCAL_HOSTS = ["127.0.0.1", "localhost", "[::1]"]
ONLY_READING = ["GET", "HEAD", "OPTIONS"]  # and browsers keep the answers from other websites


def keep_other_websites_out(app: FastAPI) -> None:
    @app.middleware("http")
    async def check(request: Request, answer: Callable[[Request], Awaitable[Response]]) -> Response:
        if request.method not in ONLY_READING and from_another_website(request.headers):
            return JSONResponse({"detail": "Other websites cannot change anything here"}, 403)
        response = await answer(request)
        # Nor may they show our pages in a frame, to trick someone into clicking on them.
        response.headers["Content-Security-Policy"] = "frame-ancestors 'none'"
        return response

    app.add_middleware(TrustedHostMiddleware, allowed_hosts=LOCAL_HOSTS, www_redirect=False)


def from_another_website(headers: Headers) -> bool:
    """Go by what the browser says about the page that asks, which the page cannot change.

    Programs other than browsers say nothing, and are let through.
    """
    if site := headers.get("sec-fetch-site"):
        # "same-site" is not enough: that can be another program on this computer.
        return site not in ("same-origin", "none")
    origin = headers.get("origin")  # all that older browsers send
    return origin is not None and origin.partition("://")[2] != headers.get("host")
