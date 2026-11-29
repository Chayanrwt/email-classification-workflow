"""
Azure Application Insights Logger for FastAPI
==============================================

This module provides comprehensive logging integration with Azure Application Insights
using OpenTelemetry. It includes:
- Structured logging with correlation IDs
- Request/Response tracking
- Performance monitoring
- Error tracking
- Custom metrics and events

Usage:
    from helpers.logger import setup_azure_monitor_logger, get_logger
    
    # Setup at application startup
    setup_azure_monitor_logger()
    
    # Get logger in your module/endpoint
    logger = get_logger(__name__)
    logger.info("Processing request", extra={"user_id": "123", "action": "login"})
"""

import logging
import os
import time
from typing import Optional, Dict, Any
from dotenv import load_dotenv
from logging import Formatter, getLogger, INFO, StreamHandler
from azure.monitor.opentelemetry import configure_azure_monitor
from opentelemetry import trace
from opentelemetry.trace import Status, StatusCode
import sys

# Fixed parent logger name
_PARENT_LOGGER_NAME = "EmailAutomationAPI"

# Global tracer for custom spans
_tracer = None

# Global flag to prevent duplicate initialization
_is_initialized = False


def setup_azure_monitor_logger(log_level=INFO) -> logging.Logger:
    """
    Configures Azure Monitor logging with OpenTelemetry for the FastAPI application.
    This should be called once at application startup.
    
    Features:
    - Sends logs to Azure Application Insights
    - Structured logging with custom properties
    - Automatic request/response correlation
    - Performance metrics tracking
    
    Args:
        log_level (int): Logging level from the `logging` module. Default is INFO.
    
    Returns:
        logging.Logger: The parent logger instance.
    
    Environment Variables Required:
        APPLICATIONINSIGHTS_CONNECTION_STRING: Azure Application Insights connection string
    """
    global _is_initialized, _tracer
    
    # Prevent duplicate initialization (important for uvicorn reload mode)
    if _is_initialized:
        parent_logger = getLogger(_PARENT_LOGGER_NAME)
        parent_logger.debug("Azure Monitor logger already initialized, skipping")
        return parent_logger
    
    load_dotenv(override=True)
    
    connection_string = os.getenv("APPLICATIONINSIGHTS_CONNECTION_STRING")
    
    if not connection_string:
        # Fallback to console logging if connection string is not available
        logging.warning(
            "APPLICATIONINSIGHTS_CONNECTION_STRING not found. "
            "Logs will only appear in console, not in Azure Application Insights."
        )
        _setup_console_logging(log_level)
        _is_initialized = True
        return getLogger(_PARENT_LOGGER_NAME)
    
    try:
        # Set environment variable for OpenTelemetry
        os.environ["APPLICATIONINSIGHTS_CONNECTION_STRING"] = connection_string
        
        # Configure Azure Monitor with OpenTelemetry
        configure_azure_monitor(
            logger_name=_PARENT_LOGGER_NAME,
            logging_formatter=Formatter(
                "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
                datefmt="%Y-%m-%d %H:%M:%S"
            ),
            resource_attributes={
                "service.name": "EmailAutomationService",
                "service.version": "1.0.0",
                "deployment.environment": os.getenv("ENVIRONMENT", "production")
            }
        )
        
        # Get parent logger
        parent_logger = getLogger(_PARENT_LOGGER_NAME)
        parent_logger.setLevel(log_level)
        
        # Also add console handler for local debugging
        console_handler = StreamHandler(sys.stdout)
        console_handler.setLevel(log_level)
        console_handler.setFormatter(
            Formatter("%(asctime)s | %(levelname)-8s | %(name)s | %(message)s")
        )
        parent_logger.addHandler(console_handler)
        
        # Initialize global tracer
        global _tracer
        _tracer = trace.get_tracer(_PARENT_LOGGER_NAME)
        
        parent_logger.info("✓ Azure Application Insights logging configured successfully")
        parent_logger.info(f"✓ Service: EmailAutomationService | Environment: {os.getenv('ENVIRONMENT', 'production')}")
        
        # Mark as initialized to prevent duplicate setup
        _is_initialized = True
        
        return parent_logger
        
    except Exception as e:
        logging.error(f"Failed to configure Azure Application Insights: {str(e)}")
        logging.warning("Falling back to console-only logging")
        _setup_console_logging(log_level)
        _is_initialized = True
        return getLogger(_PARENT_LOGGER_NAME)


def _setup_console_logging(log_level=INFO):
    """
    Sets up basic console logging as a fallback.
    Used when Azure Application Insights is not available.
    """
    logging.basicConfig(
        level=log_level,
        format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
        handlers=[StreamHandler(sys.stdout)]
    )


def get_logger(name: str) -> logging.Logger:
    """
    Returns a logger prefixed with the parent logger name.
    
    This creates a hierarchical logger structure where all logs are organized
    under the parent logger "EmailAutomationAPI".
    
    Args:
        name (str): Name for this logger (usually __name__ of the module)
    
    Returns:
        logging.Logger: Configured logger instance
    
    Example:
        ```python
        from helpers.logger import get_logger
        
        logger = get_logger(__name__)
        logger.info("User login successful", extra={"user_id": "123"})
        logger.error("Database connection failed", extra={"db_host": "localhost"})
        ```
    """
    full_logger_name = f"{_PARENT_LOGGER_NAME}.{name}" if name != "__main__" else _PARENT_LOGGER_NAME
    logger = logging.getLogger(full_logger_name)
    logger.setLevel(logging.INFO)
    return logger


def get_tracer():
    """
    Returns the global OpenTelemetry tracer for creating custom spans.
    
    Returns:
        Tracer: OpenTelemetry tracer instance
    """
    global _tracer
    if _tracer is None:
        _tracer = trace.get_tracer(_PARENT_LOGGER_NAME)
    return _tracer


class LogContext:
    """
    Context manager for logging operations with timing and error tracking.
    
    This provides automatic logging of:
    - Operation start/end
    - Execution duration
    - Success/failure status
    - Automatic exception logging
    
    Example:
        ```python
        logger = get_logger(__name__)
        
        with LogContext(logger, "database_query", user_id="123", query_type="select"):
            # Your code here
            result = db.execute(query)
        ```
    """
    
    def __init__(
        self, 
        logger: logging.Logger, 
        operation_name: str,
        **context_data
    ):
        """
        Initialize logging context.
        
        Args:
            logger: Logger instance to use
            operation_name: Name of the operation being performed
            **context_data: Additional context data to include in logs
        """
        self.logger = logger
        self.operation_name = operation_name
        self.context_data = context_data
        self.start_time = None
        self.span = None
    
    def __enter__(self):
        """Start the logging context."""
        self.start_time = time.time()
        
        # Create OpenTelemetry span if tracer is available
        tracer = get_tracer()
        if tracer:
            self.span = tracer.start_span(self.operation_name)
            # Add context data as span attributes
            for key, value in self.context_data.items():
                self.span.set_attribute(key, str(value))
        
        # Log operation start
        self.logger.info(
            f"▶ Starting: {self.operation_name}",
            extra=self.context_data
        )
        return self
    
    def __exit__(self, exc_type, exc_val, exc_tb):
        """End the logging context."""
        duration_ms = int((time.time() - self.start_time) * 1000)
        
        if exc_type is not None:
            # Log error
            self.logger.error(
                f"✗ Failed: {self.operation_name} | Duration: {duration_ms}ms | Error: {str(exc_val)}",
                extra={**self.context_data, "duration_ms": duration_ms, "error": str(exc_val)},
                exc_info=True
            )
            
            # Set span status to error
            if self.span:
                self.span.set_status(Status(StatusCode.ERROR, str(exc_val)))
                self.span.record_exception(exc_val)
        else:
            # Log success
            self.logger.info(
                f"✓ Completed: {self.operation_name} | Duration: {duration_ms}ms",
                extra={**self.context_data, "duration_ms": duration_ms}
            )
            
            # Set span status to OK
            if self.span:
                self.span.set_status(Status(StatusCode.OK))
        
        # End the span
        if self.span:
            self.span.set_attribute("duration_ms", duration_ms)
            self.span.end()
        
        return False  # Don't suppress exceptions


def log_endpoint_call(logger: logging.Logger, endpoint: str, **kwargs):
    """
    Log an API endpoint call with structured data.
    
    Args:
        logger: Logger instance
        endpoint: Endpoint path being called
        **kwargs: Additional data to log
    """
    logger.info(
        f"API Call: {endpoint}",
        extra={"endpoint": endpoint, **kwargs}
    )


def log_database_operation(logger: logging.Logger, operation: str, table: str, **kwargs):
    """
    Log a database operation with structured data.
    
    Args:
        logger: Logger instance
        operation: Type of operation (SELECT, INSERT, UPDATE, DELETE)
        table: Table name
        **kwargs: Additional data to log
    """
    logger.info(
        f"DB Operation: {operation} on {table}",
        extra={"db_operation": operation, "table": table, **kwargs}
    )


def log_external_api_call(logger: logging.Logger, service: str, endpoint: str, **kwargs):
    """
    Log an external API call with structured data.
    
    Args:
        logger: Logger instance
        service: External service name
        endpoint: API endpoint
        **kwargs: Additional data to log
    """
    logger.info(
        f"External API: {service} - {endpoint}",
        extra={"external_service": service, "external_endpoint": endpoint, **kwargs}
    )