import logging

import uvicorn

from receipts.config import Settings


def main() -> None:
    settings = Settings()
    logging.basicConfig(level=settings.log_level.upper())
    uvicorn.run(
        "receipts.app:create_app",
        factory=True,
        host="127.0.0.1",  # there is no login, so no other computer may reach it
        port=settings.port,
        log_level=settings.log_level,
    )


if __name__ == "__main__":
    main()
