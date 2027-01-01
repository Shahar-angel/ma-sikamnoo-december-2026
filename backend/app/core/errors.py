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
UNAVAILABLE = AppError(503, "service_unavailable", "השירות אינו מוגדר כרגע")


def resp(status: int, code: str, message: str, headers: dict | None = None) -> JSONResponse:
    return JSONResponse({"error": {"code": code, "message": message}}, status_code=status, headers=headers)


_HTTP = {404: ("not_found", "הכתובת לא נמצאה"), 405: ("method_not_allowed", "הפעולה אינה נתמכת בכתובת זו")}


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def _app(_: Request, e: AppError):
        return resp(e.status, e.code, e.message, e.headers)

    @app.exception_handler(RequestValidationError)
    async def _validation(request: Request, e: RequestValidationError):
        # pydantic errors echo the submitted input, which may be customer data: never forward them.
        # The agent's own in-process call gets the NAME of the refused field, never its value.
        if request.scope.get("agent_internal") and e.errors():
            return resp(422, "invalid_field", str(e.errors()[0]["loc"][-1]))
        return resp(422, "validation_error", "הנתונים שנשלחו אינם תקינים")

    @app.exception_handler(StarletteHTTPException)
    async def _http(_: Request, e: StarletteHTTPException):
        code, msg = _HTTP.get(e.status_code, ("http_error", "הבקשה נכשלה"))
        return resp(e.status_code, code, msg, e.headers if e.status_code == 405 else None)
