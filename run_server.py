import os
import sys

import uvicorn

from app.config import _read_app_version
from app.main import app


def main() -> None:
    if "--version" in sys.argv[1:]:
        print(_read_app_version())
        return
    host = os.getenv("APP_HOST", "0.0.0.0")
    port = int(os.getenv("APP_PORT", "8000"))
    uvicorn.run(app, host=host, port=port)


if __name__ == "__main__":
    main()
