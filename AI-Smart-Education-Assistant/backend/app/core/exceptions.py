import logging
from fastapi import Request, status
from fastapi.responses import JSONResponse
from fastapi.exceptions import RequestValidationError
from starlette.exceptions import HTTPException as StarletteHTTPException
from app.schemas.response import ErrorResponse

logger = logging.getLogger(__name__)

async def http_exception_handler(request: Request, exc: StarletteHTTPException):
    error_response = ErrorResponse(
        status="error",
        error=exc.__class__.__name__,
        message=str(exc.detail),
        request_id=getattr(request.state, "request_id", None)
    )
    return JSONResponse(
        status_code=exc.status_code,
        content=error_response.model_dump(mode="json")
    )

async def validation_exception_handler(request: Request, exc: RequestValidationError):
    errors = exc.errors()
    sanitized_errors = []
    for error in errors:
        error_dict = dict(error)
        if "ctx" in error_dict and isinstance(error_dict["ctx"], dict):
            error_dict["ctx"] = {k: str(v) for k, v in error_dict["ctx"].items()}
        sanitized_errors.append(error_dict)
        
    error_response = ErrorResponse(
        status="error",
        error="ValidationError",
        message="Invalid request parameters",
        validation_details={"errors": sanitized_errors},
        request_id=getattr(request.state, "request_id", None)
    )
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        content=error_response.model_dump(mode="json")
    )

async def global_exception_handler(request: Request, exc: Exception):
    request_id = getattr(request.state, "request_id", None)
    logger.exception(f"Unhandled exception (request_id={request_id}): {exc}")
    error_response = ErrorResponse(
        status="error",
        error="InternalServerError",
        message="An unexpected internal server error occurred.",
        request_id=request_id
    )
    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content=error_response.model_dump(mode="json")
    )
