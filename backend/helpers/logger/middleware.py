"""
FastAPI Middleware for Request/Response Logging
===============================================

This middleware automatically logs all incoming requests and outgoing responses
to Azure Application Insights with the following information:
- Request method, path, headers
- Response status code, duration
- Client information
- Correlation IDs for request tracing
"""

import time
import uuid
from typing import Callable
from fastapi import Request, Response
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.types import ASGIApp
import logging
from opentelemetry import trace
from opentelemetry.trace import Status, StatusCode


class RequestLoggingMiddleware(BaseHTTPMiddleware):
    """
    Middleware to log all HTTP requests and responses.
    
    Automatically captures:
    - Request details (method, path, query params, headers)
    - Response details (status code, duration)
    - Client information (IP address, user agent)
    - Unique request ID for correlation
    """
    
    def __init__(self, app: ASGIApp, logger: logging.Logger):
        """
        Initialize the middleware.
        
        Args:
            app: FastAPI application
            logger: Logger instance to use for logging
        """
        super().__init__(app)
        self.logger = logger
        self.tracer = trace.get_tracer(__name__)
    
    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        """
        Process each request and log details.
        
        Args:
            request: Incoming HTTP request
            call_next: Next middleware/endpoint in the chain
            
        Returns:
            Response: HTTP response
        """
        # Generate unique request ID
        request_id = str(uuid.uuid4())[:8]
        
        # Get request details
        method = request.method
        path = request.url.path
        query_params = str(request.query_params) if request.query_params else ""
        client_host = request.client.host if request.client else "unknown"
        user_agent = request.headers.get("user-agent", "unknown")
        
        # Start timing
        start_time = time.time()
        
        # Create span for this request
        with self.tracer.start_as_current_span(f"{method} {path}") as span:
            span.set_attribute("http.method", method)
            span.set_attribute("http.url", path)
            span.set_attribute("http.request_id", request_id)
            span.set_attribute("http.client_ip", client_host)
            
            # Log incoming request
            self.logger.info(
                f"→ Incoming Request [{request_id}] {method} {path}",
                extra={
                    "request_id": request_id,
                    "method": method,
                    "path": path,
                    "query_params": query_params,
                    "client_ip": client_host,
                    "user_agent": user_agent,
                    "event_type": "request_start"
                }
            )
            
            # Process request
            try:
                response = await call_next(request)
                status_code = response.status_code
                
                # Calculate duration
                duration_ms = int((time.time() - start_time) * 1000)
                
                # Set span attributes
                span.set_attribute("http.status_code", status_code)
                span.set_attribute("http.duration_ms", duration_ms)
                
                # Capture response body for error status codes (4xx, 5xx)
                error_details = None
                if status_code >= 400:
                    try:
                        # Read response body to capture error details
                        response_body = b''
                        async for chunk in response.body_iterator:
                            response_body += chunk
                        
                        # Try to decode as JSON for structured errors
                        import json
                        try:
                            error_details = json.loads(response_body.decode())
                            # For 422 validation errors, extract field and message
                            if status_code == 422 and isinstance(error_details, dict):
                                if "detail" in error_details:
                                    # Pydantic validation error format
                                    if isinstance(error_details["detail"], list) and len(error_details["detail"]) > 0:
                                        first_error = error_details["detail"][0]
                                        error_details["error_field"] = ".".join(map(str, first_error.get("loc", [])))
                                        error_details["error_message"] = first_error.get("msg", "")
                                        error_details["error_input"] = str(first_error.get("input", ""))[:200]  # Truncate
                        except (json.JSONDecodeError, UnicodeDecodeError):
                            # If not JSON, store as plain text
                            error_details = {"error_body": response_body.decode()[:500]}  # Truncate long responses
                        
                        # Recreate response with same body
                        from starlette.responses import Response as StarletteResponse
                        response = StarletteResponse(
                            content=response_body,
                            status_code=status_code,
                            headers=dict(response.headers),
                            media_type=response.media_type
                        )
                    except Exception as e:
                        # If error reading body, continue without it
                        self.logger.debug(f"Could not read response body: {str(e)}")
                
                # Determine log level based on status code
                if status_code >= 500:
                    log_level = logging.ERROR
                    span.set_status(Status(StatusCode.ERROR, f"HTTP {status_code}"))
                    status_symbol = "✗"
                elif status_code >= 400:
                    log_level = logging.WARNING
                    span.set_status(Status(StatusCode.ERROR, f"HTTP {status_code}"))
                    status_symbol = "⚠"
                else:
                    log_level = logging.INFO
                    span.set_status(Status(StatusCode.OK))
                    status_symbol = "✓"
                
                # Build log message
                log_message = f"← Response [{request_id}] {status_symbol} {method} {path} | Status: {status_code} | Duration: {duration_ms}ms"
                
                # Add error details to message for better visibility
                if error_details:
                    if status_code == 422 and "error_field" in error_details:
                        log_message += f" | Validation Error: {error_details['error_field']} - {error_details['error_message']}"
                    elif isinstance(error_details, dict) and "detail" in error_details:
                        detail_str = str(error_details["detail"])[:200]  # Truncate
                        log_message += f" | Error: {detail_str}"
                
                # Build extra fields
                log_extra = {
                    "request_id": request_id,
                    "method": method,
                    "path": path,
                    "status_code": status_code,
                    "duration_ms": duration_ms,
                    "client_ip": client_host,
                    "event_type": "request_complete"
                }
                
                # Add error details to customDimensions for Azure
                if error_details:
                    if isinstance(error_details, dict):
                        # Add all error fields to log extra
                        for key, value in error_details.items():
                            if key not in log_extra:  # Don't overwrite existing fields
                                log_extra[f"error_{key}"] = str(value)[:500]  # Truncate long values
                
                # Log response
                self.logger.log(
                    log_level,
                    log_message,
                    extra=log_extra
                )
                
                # Add request ID to response headers for client-side tracing
                response.headers["X-Request-ID"] = request_id
                
                return response
                
            except Exception as e:
                # Calculate duration
                duration_ms = int((time.time() - start_time) * 1000)
                
                # Get exception details
                import traceback
                exception_type = type(e).__name__
                exception_message = str(e)
                exception_traceback = ''.join(traceback.format_exception(type(e), e, e.__traceback__))
                
                # Get the last line of traceback (where error occurred)
                tb_lines = traceback.format_tb(e.__traceback__)
                error_location = tb_lines[-1].strip() if tb_lines else "Unknown location"
                
                # Build comprehensive error message
                error_summary = f"{exception_type}: {exception_message}"
                
                # Log exception with full details
                self.logger.error(
                    f"✗ EXCEPTION [{request_id}] {method} {path} | "
                    f"Duration: {duration_ms}ms | {error_summary}",
                    extra={
                        "request_id": request_id,
                        "method": method,
                        "path": path,
                        "duration_ms": duration_ms,
                        "error_message": exception_message,
                        "error_type": exception_type,
                        "error_summary": error_summary,
                        "error_location": error_location,
                        "error_traceback": exception_traceback[:2000],  # Truncate very long tracebacks
                        "client_ip": client_host,
                        "event_type": "exception"
                    },
                    exc_info=True
                )
                
                # Set span status to error
                span.set_status(Status(StatusCode.ERROR, error_summary))
                span.record_exception(e)
                
                # Re-raise the exception
                raise


class PerformanceMonitoringMiddleware(BaseHTTPMiddleware):
    """
    Middleware to monitor slow requests and log performance warnings.
    """
    
    def __init__(self, app: ASGIApp, logger: logging.Logger, slow_threshold_ms: int = 5000):
        """
        Initialize the middleware.
        
        Args:
            app: FastAPI application
            logger: Logger instance
            slow_threshold_ms: Threshold in milliseconds to consider a request slow
        """
        super().__init__(app)
        self.logger = logger
        self.slow_threshold_ms = slow_threshold_ms
    
    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        """Process request and check performance."""
        start_time = time.time()
        
        response = await call_next(request)
        
        duration_ms = int((time.time() - start_time) * 1000)
        
        # Log slow requests
        if duration_ms > self.slow_threshold_ms:
            self.logger.warning(
                f"⚠ Slow Request Detected: {request.method} {request.url.path} | "
                f"Duration: {duration_ms}ms (threshold: {self.slow_threshold_ms}ms)",
                extra={
                    "method": request.method,
                    "path": request.url.path,
                    "duration_ms": duration_ms,
                    "threshold_ms": self.slow_threshold_ms,
                    "event_type": "slow_request"
                }
            )
        
        return response
