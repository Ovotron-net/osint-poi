"""Run the API locally: ``uv run python -m osint_poi``."""

import logging

import uvicorn


def main() -> None:
    # uvicorn sets up only its own loggers; without this, why a token was
    # refused (logged at INFO, never sent to the caller) would be lost.
    logging.basicConfig(level=logging.INFO)
    uvicorn.run("osint_poi.app:create_app", factory=True, host="127.0.0.1", port=8000)


if __name__ == "__main__":
    main()
