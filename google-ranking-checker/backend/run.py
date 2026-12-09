"""Local development server launcher bound strictly to 127.0.0.1:8001."""

import uvicorn

from app.config import get_config

if __name__ == "__main__":
    cfg = get_config()
    uvicorn.run(
        "app.main:app",
        host=cfg.backend_host,
        port=cfg.backend_port,
        reload=False,
    )
