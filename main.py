from contextlib import asynccontextmanager
import logging
import os

import uvicorn
from fastapi import FastAPI, Request
from fastapi.exceptions import HTTPException as FastAPIHTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

from src.api.routes import router as api_router
from src.api.routes.websocket import router as ws_router
from src.config.config_manager import ConfigManager
from src.config.lifespan_manager import LazyDBManager, on_shutdown, on_startup
from src.runtime.dependencies import set_runtime_context
from src.security.auth import validate_security_configuration
from src.security.path_policy import resolve_path_inside, safe_filename


def install_exception_handlers(app: FastAPI) -> None:
    logger = logging.getLogger("logger_config")

    @app.exception_handler(Exception)
    async def global_exception_handler(request: Request, exc: Exception):
        if isinstance(exc, FastAPIHTTPException):
            return JSONResponse(
                status_code=exc.status_code,
                content={"status": "error", "detail": exc.detail},
                headers=exc.headers,
            )

        logger.exception("Unhandled exception on route %s", request.url.path)
        return JSONResponse(
            status_code=500,
            content={"status": "error", "detail": "Internal server error."},
        )


def install_security_headers(app: FastAPI, config: ConfigManager) -> None:
    content_security_policy = config.get("server.security_headers.content_security_policy")

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        if content_security_policy:
            response.headers["Content-Security-Policy"] = str(content_security_policy)
        return response


def required_text_config(config: ConfigManager, key: str) -> str:
    value = config.get(key)
    if value is None or not str(value).strip():
        raise ValueError(f"Missing required configuration: {key}")
    return str(value).strip()


def create_app(config_path: str = "config.yaml") -> FastAPI:
    config = ConfigManager(config_path=config_path)
    validate_security_configuration(config)

    @asynccontextmanager
    async def lifespan(fastapi_app: FastAPI):
        on_startup(fastapi_app)
        try:
            yield
        finally:
            on_shutdown(fastapi_app)

    app = FastAPI(
        title=required_text_config(config, "server.openapi.title"),
        description=required_text_config(config, "server.openapi.description"),
        version=required_text_config(config, "server.openapi.version"),
        lifespan=lifespan,
    )

    app.state.config = config
    app.state.db = LazyDBManager(config)
    set_runtime_context(config=config, db=app.state.db)

    origins = config.get("server.allow_origins") or []
    allow_credentials = "*" not in origins
    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_credentials=allow_credentials,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    allowed_hosts = config.get("server.allowed_hosts") or []
    if allowed_hosts:
        app.add_middleware(TrustedHostMiddleware, allowed_hosts=allowed_hosts)

    install_exception_handlers(app)
    install_security_headers(app, config)

    app.include_router(api_router, prefix="/api")
    app.include_router(ws_router)

    model_dir = config.get("storage.model_dir")
    public_model_files = set(config.get("server.public_model_files") or [])

    @app.get("/model-assets/{filename}", include_in_schema=False)
    async def get_public_model_asset(filename: str):
        try:
            safe_name = safe_filename(filename)
            if safe_name not in public_model_files:
                raise ValueError("Model asset is not public.")
            model_path = resolve_path_inside(
                os.path.join(model_dir, safe_name),
                [model_dir],
                must_exist=True,
            )
        except ValueError as exc:
            return JSONResponse(status_code=404, content={"detail": str(exc)})
        return FileResponse(model_path)

    static_dir = config.get("server.static_dir")
    if static_dir and os.path.isdir(static_dir):
        app.mount("/", StaticFiles(directory=static_dir, html=True, check_dir=False), name="frontend")
    elif static_dir:
        logging.getLogger(__name__).warning(
            "Frontend static directory '%s' does not exist; skipping static mount.",
            static_dir,
        )

    return app


app = create_app()


def run_server() -> None:
    config = ConfigManager()
    host = config.get("server.host")
    port = config.get("server.port")
    uvicorn.run("main:app", host=host, port=int(port), reload=False)


if __name__ == "__main__":
    run_server()
