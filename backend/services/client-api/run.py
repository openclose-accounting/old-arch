#!/usr/bin/env python3
"""Dev entrypoint: `python run.py` (or `make client-api`)."""
import uvicorn

if __name__ == "__main__":
    uvicorn.run("clientapi.api:app", host="0.0.0.0", port=8000, reload=True)
