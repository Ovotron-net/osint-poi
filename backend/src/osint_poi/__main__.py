"""Run the API locally: ``uv run python -m osint_poi``."""

import uvicorn


def main() -> None:
    uvicorn.run("osint_poi.app:create_app", factory=True, host="127.0.0.1", port=8000)


if __name__ == "__main__":
    main()
