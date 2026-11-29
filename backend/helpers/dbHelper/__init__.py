import os
from fastapi import HTTPException

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

# Import centralized logger with LogContext
from helpers.logger import get_logger, LogContext

logger = get_logger("dbHelper")

# Database connection settings
DATABASE_URL = os.getenv("DATABASE_URL")
# Initialize database engine only if DATABASE_URL is set
engine = None
SessionLocal = None

if DATABASE_URL:
    try:
        engine = create_engine(DATABASE_URL)
        SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
        logger.info("✓ Database engine initialized", extra={"database_url": DATABASE_URL[:50] + "..." if len(DATABASE_URL) > 50 else DATABASE_URL})
    except Exception as e:
        logger.error(f"✗ Failed to initialize database engine: {str(e)}", exc_info=True)
else:
    logger.warning("⚠ DATABASE_URL not set - database operations will fail")

# Dependency for database session
def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

def execute_query(db, query, params):
    """Execute a database query with structured logging."""
    # Extract query type (SELECT, INSERT, UPDATE, DELETE)
    query_str = str(query).strip()
    query_type = query_str.split()[0].upper() if query_str else "UNKNOWN"
    
    # Get function or table name from query
    import re
    function_match = re.search(r'FROM\s+(\w+)\s*\(', query_str, re.IGNORECASE)
    table_match = re.search(r'FROM\s+(\w+)', query_str, re.IGNORECASE)
    target = function_match.group(1) if function_match else (table_match.group(1) if table_match else "unknown")
    
    with LogContext(
        logger, 
        "database_query",
        query_type=query_type,
        target=target,
        param_count=len(params) if params else 0
    ):
        try:
            result = []
            result = db.execute(query, params)
            rows = result.fetchall()
            if len(rows) > 0:
                column_names = result.keys()
                result = [dict(zip(column_names, row)) for row in rows]
            else:
                result = []
            
            logger.info(f"Query executed successfully", extra={
                "query_type": query_type,
                "target": target,
                "row_count": len(result)
            })
            return result
        except Exception as e:
            logger.error(
                f"Query execution failed: {str(e)}", 
                extra={
                    "query_type": query_type,
                    "target": target,
                    "query_preview": query_str[:200]
                },
                exc_info=True
            )
            raise HTTPException(status_code=500, detail=f"Database error: {str(e)}")
