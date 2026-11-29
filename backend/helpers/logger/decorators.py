"""
Logging Decorators for FastAPI Endpoints
========================================

Provides decorators to automatically log endpoint execution with minimal code changes.
"""

import functools
import time
import logging
import asyncio
from typing import Callable, Any
from opentelemetry import trace


def log_endpoint(
    logger: logging.Logger = None,
    endpoint_name: str = None,
    include_args: bool = False,
    include_result: bool = False
):
    """
    Decorator to automatically log endpoint execution.
    
    Features:
    - Logs endpoint start and completion
    - Tracks execution duration
    - Logs errors with full traceback
    - Optional argument and result logging
    
    Args:
        logger: Logger instance (if None, creates one from function module)
        endpoint_name: Custom name for the endpoint (if None, uses function name)
        include_args: Whether to log function arguments
        include_result: Whether to log function result
    
    Example:
        ```python
        from helpers.logger.decorators import log_endpoint
        from helpers.logger import get_logger
        
        logger = get_logger(__name__)
        
        @app.post("/users")
        @log_endpoint(logger=logger, endpoint_name="create_user")
        async def create_user(user: User):
            # Your code here
            return {"id": "123"}
        ```
    """
    def decorator(func: Callable) -> Callable:
        # Get logger if not provided
        nonlocal logger
        if logger is None:
            logger = logging.getLogger(func.__module__)
        
        # Get endpoint name if not provided
        name = endpoint_name or func.__name__
        
        @functools.wraps(func)
        async def async_wrapper(*args, **kwargs) -> Any:
            start_time = time.time()
            
            # Prepare context data
            context = {"endpoint": name}
            if include_args:
                context["args"] = str(args) if args else ""
                context["kwargs"] = {k: str(v)[:100] for k, v in kwargs.items()}  # Limit length
            
            # Log start
            logger.info(
                f"▶ Executing endpoint: {name}",
                extra=context
            )
            
            try:
                # Execute function
                result = await func(*args, **kwargs)
                
                # Calculate duration
                duration_ms = int((time.time() - start_time) * 1000)
                
                # Prepare completion context
                completion_context = {**context, "duration_ms": duration_ms}
                if include_result:
                    completion_context["result"] = str(result)[:200]  # Limit length
                
                # Log success
                logger.info(
                    f"✓ Endpoint completed: {name} | Duration: {duration_ms}ms",
                    extra=completion_context
                )
                
                return result
                
            except Exception as e:
                # Calculate duration
                duration_ms = int((time.time() - start_time) * 1000)
                
                # Log error
                logger.error(
                    f"✗ Endpoint failed: {name} | Duration: {duration_ms}ms | Error: {str(e)}",
                    extra={**context, "duration_ms": duration_ms, "error": str(e)},
                    exc_info=True
                )
                
                # Re-raise exception
                raise
        
        @functools.wraps(func)
        def sync_wrapper(*args, **kwargs) -> Any:
            start_time = time.time()
            
            # Prepare context data
            context = {"endpoint": name}
            if include_args:
                context["args"] = str(args) if args else ""
                context["kwargs"] = {k: str(v)[:100] for k, v in kwargs.items()}
            
            # Log start
            logger.info(
                f"▶ Executing endpoint: {name}",
                extra=context
            )
            
            try:
                # Execute function
                result = func(*args, **kwargs)
                
                # Calculate duration
                duration_ms = int((time.time() - start_time) * 1000)
                
                # Prepare completion context
                completion_context = {**context, "duration_ms": duration_ms}
                if include_result:
                    completion_context["result"] = str(result)[:200]
                
                # Log success
                logger.info(
                    f"✓ Endpoint completed: {name} | Duration: {duration_ms}ms",
                    extra=completion_context
                )
                
                return result
                
            except Exception as e:
                # Calculate duration
                duration_ms = int((time.time() - start_time) * 1000)
                
                # Log error
                logger.error(
                    f"✗ Endpoint failed: {name} | Duration: {duration_ms}ms | Error: {str(e)}",
                    extra={**context, "duration_ms": duration_ms, "error": str(e)},
                    exc_info=True
                )
                
                # Re-raise exception
                raise
        
        # Return appropriate wrapper based on function type
        if asyncio.iscoroutinefunction(func):
            return async_wrapper
        else:
            return sync_wrapper
    
    return decorator
