"""One error shape for everything: {"error": {"code", "message"}}, Hebrew, no internals."""
import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

log = logging.getLogger("app")


class AppError(Exception):
    def __init__(self, status: int, code: str, message: str, headers: dict | None = None):
        self.status, self.code, self.message, self.headers = status, code, message, headers


UNAUTHORIZED = AppError(401, "unauthorized", "נדרשת התחברות מחדש", {"WWW-Authenticate": "Bearer"})
NOT_FOUND = AppError(404, "not_found", "הפריט לא נמצא")


def _resp(status: int, code: str, message: str, headers: dict | None = None) -> JSONResponse:
    return JSONResponse({"error": {"code": code, "message": message}}, status_code=status, headers=headers)


_HTTP = {404: ("not_found", "הכתובת לא נמצאה"), 405: ("method_not_allowed", "הפעולה אינה נתמכת בכתובת זו")}


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def _app(_: Request, e: AppError):
        return _resp(e.status, e.code, e.message, e.headers)

    @app.exception_handler(RequestValidationError)
    async def _validation(_: Request, __: RequestValidationError):
        # pydantic errors echo the submitted input, which may be customer data: never forward them.
        return _resp(422, "validation_error", "הנתונים שנשלחו אינם תקינים")

    @app.exception_handler(StarletteHTTPException)
    async def _http(_: Request, e: StarletteHTTPException):
        code, msg = _HTTP.get(e.status_code, ("http_error", "הבקשה נכשלה"))
        return _resp(e.status_code, code, msg, e.headers if e.status_code == 405 else None)

    @app.exception_handler(Exception)
    async def _unhandled(request: Request, e: Exception):
        # Type and path only: exception text and tracebacks can contain bodies, tokens or customer data.
        log.error("unhandled %s on %s %s", type(e).__name__, request.method, request.url.path)
        return _resp(500, "internal_error", "אירעה שגיאה. נסו שוב מאוחר יותר")
