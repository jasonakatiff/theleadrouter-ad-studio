"""Canonical error-envelope APIRoute for platform settings and workspace endpoints."""

from fastapi import HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute

from app.telemetry.runtime import capture_exception


def platform_failure(status_code: int, code: str, message: str, details=None) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content={"error": {"code": code, "message": message, "details": details}},
    )


class SettingsRoute(APIRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()

        async def route(request):
            try:
                return await handler(request)
            except RequestValidationError as error:
                capture_exception(error, "platform.settings_route")
                details = [
                    {"field": ".".join(map(str, item["loc"])), "message": item["msg"]}
                    for item in error.errors()
                ]
                return platform_failure(
                    422, "VALIDATION_ERROR", "Check the supplied settings.", details
                )
            except HTTPException as error:
                capture_exception(error, "platform.settings_route")
                code = (
                    "UNAUTHORIZED"
                    if error.status_code == 401
                    else ("FORBIDDEN" if error.status_code == 403 else "REQUEST_FAILED")
                )
                return platform_failure(error.status_code, code, str(error.detail))

        return route
