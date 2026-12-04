"""Server-sent-events framing for the chat streaming endpoints."""

import json

# Once streaming has begun the HTTP status is already sent — errors travel
# in-band as an `error` event; clients must handle both channels.
SSE_HEADERS = {
    "Cache-Control": "no-cache",
    # nginx: disable per-response proxy buffering so frames flush immediately
    "X-Accel-Buffering": "no",
}


def sse_frame(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"
