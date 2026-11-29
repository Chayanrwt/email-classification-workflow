from fastapi import Depends, FastAPI, HTTPException, UploadFile, File, Body, Query
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware 
from tempfile import NamedTemporaryFile  # Import NamedTemporaryFile
from pydantic import BaseModel
from typing import List, Optional
from collections import defaultdict
import logging
import sys
import json
import os
import uvicorn
import re
from helpers.timeZoneHelper import convert_timezone_to_pst, validate_datetime_format
from helpers.thankYouClassification import classify_thank_you_email, ThankYouClassificationResult
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field
import logging
from helpers.emailClassification import classify_email_content, ClassificationResult
from pydantic import BaseModel, Field, field_validator
import uuid
from dotenv import load_dotenv
from fastapi import HTTPException, status
import traceback

# =============================================================================
# AZURE APPLICATION INSIGHTS LOGGING SETUP
# =============================================================================
# Load environment variables first
load_dotenv()

# Import enhanced logger
from helpers.logger import setup_azure_monitor_logger, get_logger, LogContext
from helpers.logger.middleware import RequestLoggingMiddleware, PerformanceMonitoringMiddleware

# Initialize Azure Monitor logging
# This must be done BEFORE creating the FastAPI app
try:
    app_logger = setup_azure_monitor_logger(log_level=logging.INFO)
    app_logger.info("=" * 80)
    app_logger.info("EMAIL AUTOMATION API - Starting up")
    app_logger.info("=" * 80)
except Exception as e:
    logging.error(f"Failed to initialize Azure Monitor logger: {str(e)}")
    app_logger = logging.getLogger(__name__)

# Create logger for main module
logger = get_logger(__name__)

# Import other dependencies
from helpers.dbHelper import get_db
from helpers.htmlHelper import extract_para_message, mask_credit_card, mask_sensitive_data

# =============================================================================
# CREATE FASTAPI APPLICATION
# =============================================================================
app = FastAPI(
    title="Email Automation API",
    description="API for email processing, classification, and automation",
    version="1.0.0"
)

# =============================================================================
# CONFIGURE OPENTELEMETRY INSTRUMENTATION
# =============================================================================
# Instrument FastAPI for automatic tracing
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor

# Check if already instrumented (prevents duplicate instrumentation in reload mode)
if not FastAPIInstrumentor().is_instrumented_by_opentelemetry:
    try:
        FastAPIInstrumentor.instrument_app(app)
        logger.info("✓ OpenTelemetry FastAPI instrumentation enabled")
    except Exception as e:
        logger.error(f"✗ Failed to instrument FastAPI: {str(e)}")
else:
    logger.debug("FastAPI already instrumented, skipping")

# =============================================================================
# ADD LOGGING MIDDLEWARE
# =============================================================================
# Add request/response logging middleware
app.add_middleware(RequestLoggingMiddleware, logger=app_logger)

# Add performance monitoring middleware (logs requests slower than 5 seconds)
app.add_middleware(PerformanceMonitoringMiddleware, logger=app_logger, slow_threshold_ms=5000)

logger.info("✓ Logging middleware configured")
# change to be done in main.py
# Serve Next.js static files
app.mount("/_next", StaticFiles(directory="out/_next"), name="_next")

# Specify the origins you want to allow. Use "*" to allow all origins.
# origins = [ "*" ]  # Replace with your UI's origin

# app.add_middleware(
#     CORSMiddleware,
#     allow_origins=origins,  # Allows specified origins
#     allow_credentials=True,  # Allows cookies, authorization headers, etc.
#     allow_methods=["*"],  # Allows all methods (GET, POST, PUT, DELETE, etc.)
#     allow_headers=["*"],  # Allows all headers
# )

class HtmlRequest(BaseModel):
    html: str

class HtmlRequestV2(BaseModel):
    html: str
    subject: str

class UploadFile(BaseModel):
    filePath: str
    fileContent: str

class DownloadFile(BaseModel):
    filePath: str

class ClassificationDetail(BaseModel):
    Activity_Sub_Type: str
    OpenAI_Class: str

class ClassificationDetails(BaseModel):
    data: List[ClassificationDetail]

class BlobPathRequest(BaseModel):
    blob_file_path: str

class TextMail(BaseModel):
    text_mail: str

class EmailText(BaseModel):
    email_text: str

class EmailItem(BaseModel):
    toRecipients: str 

class EmailReport(BaseModel):
    email: str
    EmailProcessed: int
    EmailSuccess: int
    EmailFailure: int


# User model for request validation
class Login(BaseModel):
    # UserName: str
    Password: str
    EmailId: str

# Define the AnnotatedData model
class AnnotatedData(BaseModel):
    id: str
    category: str
    status: Optional[str] = None
    summary: str
    emailId: str

class Accuracy(BaseModel):
    usecase: str
    module: str 
    from_date: str  
    to_date: str  
   
class Login(BaseModel):
    EmailId: str
    Password: str
    usecase: Optional[str] = None
    role: Optional[str] = None


class EmailLogs(BaseModel):
    email_log_id: str
    messageid: str
    status: str
    errormessage: str

class EmailBody(BaseModel):
    id: str
    messageid: str
    conversationid: str
    hasattachments: bool
    subject: str
    importance: str
    ishtml: bool
    sender: str
    torecipients: str
    ccrecipients: Optional[str]
    bccrecipients: Optional[str]
    usecase: str
    module: str
    email_body_id: Optional[str] = None
    bodypreview: Optional[str] = None
    body: Optional[str] = None

class EmailAttachment(BaseModel):
    email_attachment_id: str
    messageid: str
    attachment_name: str 
    attachment_path: str


class LLMResponse(BaseModel):
    llm_response_id: str
    messageid: str
    query_type: str
    response: str


# =============================================================================
# EMAIL CLASSIFICATION MODELS
# =============================================================================

class EmailClassificationRequest(BaseModel):
    """Request model for email classification
    
    Expected format:
    - First line: Email subject
    - Rest: Email body (starts after greetings like Hi, Hello, etc.)
    """
    result: str = Field(
        ..., 
        min_length=1, 
        max_length=50000, 
        description="Email content with subject on first line, body follows"
    )


class EmailClassificationResponse(BaseModel):
    """Response model with classification, priority, and confidence"""
    result: ClassificationResult

# =============================================================================
# TIMEZONE CONVERSION MODELS
# =============================================================================

class TimezoneConversionRequest(BaseModel):
    """Request model for timezone conversion to PST
    
    Supports dynamic date formats:
    - "10:00am - Monday, October 28, 2025 (Central Time)"
    - "08:30am - Monday, 8 December 2025 (Pacific Time - US & Canada)"
    - "07:30am - Friday, 19 December 2025 (Arizona, Yukon Time)"
    """
    datetime_str: str = Field(
        ..., 
        description="Datetime string with source timezone information (flexible format)",
        min_length=10
    )

    class Config:
        json_schema_extra = {
            "examples": [
                {
                    "datetime_str": "10:00am - Monday, October 28, 2025 (Central Time)"
                },
                {
                    "datetime_str": "08:30am - Monday, 8 December 2025 (Pacific Time - US & Canada)"
                },
                {
                    "datetime_str": "07:30am - Friday, 19 December 2025 (Arizona)"
                }
            ]
        }


class TimezoneConversionResponse(BaseModel):
    """Response model for timezone conversion to PST"""
    original_datetime: str
    original_timezone_input: str
    source_timezone_iana: str
    converted_datetime_pst: str
    pst_timezone_abbr: str
    utc_offset: str


# # =============================================================================
# # Exclusion List Models
# # =============================================================================

from typing import Optional, List
from pydantic import BaseModel, validator, Field
from fastapi import Query, Depends, HTTPException
from fastapi.responses import JSONResponse

class ExclusionListRequest(BaseModel):
    values: List[str] = Field(..., description="List of emails/domains/local-parts")
    company: Optional[str] = Field(None, description="Company: HAL or SBN (optional, if not provided applies to both)")
    type: str = Field(..., description="Type: PCC or GR")
    
    @validator('values', pre=True)
    def split_values(cls, v):
        """Handle comma-separated string from UI"""
        if isinstance(v, str):
            values = [item.strip() for item in v.split(',') if item.strip()]
            if not values:
                raise ValueError('Values cannot be empty')
            return values
        if not v:
            raise ValueError('Values are required')
        return v
    
    @validator('company')
    def validate_company(cls, v):
        # Allow None or null
        if v is None:
            return None
        
        # Reject empty strings
        if isinstance(v, str):
            v = v.strip()
            if v == '':
                return None  # Treat empty string as None
            
            v = v.upper()  # Normalize to uppercase
            if v not in ['HAL', 'SBN']:
                raise ValueError('Company must be either HAL or SBN')
            return v
        
        return None
    
    @validator('type')
    def validate_type(cls, v):
        if not v or (isinstance(v, str) and v.strip() == ''):
            raise ValueError('Type is required and cannot be empty')
        v = v.strip().upper()  # Normalize to uppercase
        if v not in ['PCC', 'GR']:
            raise ValueError('Type must be either PCC or GR')
        return v



# =============================================================================
# THANK YOU EMAIL CLASSIFICATION MODELS
# =============================================================================

class ThankYouEmailRequest(BaseModel):
    """Request model for thank you email classification"""
    email_subject: str = Field(
        ...,
        min_length=1,
        max_length=1000,
        description="Email subject line"
    )
    email_body: str = Field(
        ...,
        min_length=1,
        max_length=50000,
        description="Email body content"
    )
    email_from: str = Field(
        ...,
        min_length=1,
        max_length=500,
        description="Email sender address"
    )


class ThankYouEmailResponse(BaseModel):
    """Response model for thank you email classification"""
    result: ThankYouClassificationResult

# =============================================================================
# =============================================================================
# After: app = FastAPI()

@app.get("/health", tags=["Maintenance"])
async def health_check():
    """
    Health check endpoint for liveness and readiness probes.
    Returns 200 and a simple status message if service is running.
    """

    # Optional: Check dependencies, DB, env variables, etc.
    # db_status = "ok" or "fail"
    # more checks can be added

    return {"status": "ok", "detail": "Service is running", "environment": os.getenv("ENVIRONMENT", "dev")}

@app.get("/test-logs", tags=["Maintenance"])
async def test_logs():
    """
    Enhanced test endpoint to verify Azure Application Insights logging is working.
    
    This endpoint demonstrates:
    - Different log levels (INFO, WARNING, ERROR, DEBUG)
    - Structured logging with custom properties
    - Correlation with request IDs
    - Performance tracking
    """
    request_id = str(uuid.uuid4())[:8]
    endpoint_logger = get_logger(f"{__name__}.test_logs")
    
    # Start timing
    import time
    start_time = time.time()
    
    # INFO level log with custom properties
    endpoint_logger.info(
        f"Test logs endpoint called",
        extra={
            "request_id": request_id,
            "endpoint": "/test-logs",
            "test_type": "logging_verification",
            "environment": os.getenv("ENVIRONMENT", "production")
        }
    )
    
    # DEBUG level log (will appear in Application Insights if log level is DEBUG)
    endpoint_logger.debug(
        f"Debug information",
        extra={
            "request_id": request_id,
            "detail": "This is a debug message for troubleshooting"
        }
    )
    
    # WARNING level log
    endpoint_logger.warning(
        f"Test warning log",
        extra={
            "request_id": request_id,
            "warning_type": "test_warning",
            "severity": "medium"
        }
    )
    
    # Simulate some work
    time.sleep(0.1)
    
    # Calculate duration
    duration_ms = int((time.time() - start_time) * 1000)
    
    # Final success log
    endpoint_logger.info(
        f"Test logs completed successfully",
        extra={
            "request_id": request_id,
            "duration_ms": duration_ms,
            "status": "success"
        }
    )
    
    return {
        "status": "success",
        "request_id": request_id,
        "duration_ms": duration_ms,
        "message": "Logs sent to Azure Application Insights",
        "instructions": {
            "step1": "Open Azure Portal",
            "step2": "Navigate to your Application Insights resource",
            "step3": "Go to 'Logs' section",
            "step4": f"Search for request_id: {request_id}",
            "step5": "You should see multiple log entries with different severity levels"
        }
    }


## This function modified and it presen in the belwo
# @app.get("/azure_exclusion_list")
# async def azure_exclusion_list(
#     emailid: str = Query(..., description="This is emailid in the table"),
#     db = Depends(get_db),
# ):
#     """
#     API endpoint to fetch email details from the emailid in the tables.
#     """
#     logger.info(f"Fetching email id from the exclusion_list table: {emailid}")
#     from helpers.dbHelper.azureExecuteQuery import get_emailid_from_exclusion_list_db
#     try:
#         # Fetch email details from the database
#         email_details = get_emailid_from_exclusion_list_db(db, emailid)
#         return email_details
#     except Exception as e:
#         logger.error(f"Error fetching email details: {str(e)}")
#         raise HTTPException(status_code=500, detail=f"Database error: {str(e)}")


@app.get("/fetch_prompts")
async def fetch_prompts(
    usecase: str = Query(..., description="Usecase"),
    module: str = Query(..., description="Module"),
    db = Depends(get_db),
):
    """
    API endpoint to fetch prompts from the llm_prompts in the tables.
    """
    from helpers.dbHelper.azureExecuteQuery import get_prompts_db
    
    with LogContext(logger, "fetch_prompts", usecase=usecase, app_module=module):
        try:
            prompts = get_prompts_db(db, usecase, module)

            if not prompts:
                logger.warning(f"Prompts not found", extra={"usecase": usecase, "app_module": module})
                raise HTTPException(status_code=404, detail="Prompt not found")        
            
            logger.info(f"✓ Prompts fetched successfully", extra={"prompt_count": len(prompts)})
            return JSONResponse(status_code=200, content=prompts)

        except HTTPException:
            raise
        except Exception as e:
            logger.error(f"Error fetching prompts: {str(e)}", exc_info=True)
            raise HTTPException(status_code=500, detail=f"Database error: {str(e)}")

@app.post("/azure_email_logs")
async def azure_email_logs(logs: EmailLogs, db = Depends(get_db)):
    """
    API endpoint to insert email logs into the tables.
    """
    from helpers.dbHelper.azureExecuteQuery import insert_from_email_logs_db
    
    with LogContext(logger, "insert_email_logs", email_log_id=logs.email_log_id, messageid=logs.messageid, status=logs.status):
        try:
            insert_from_email_logs_db(db, logs.email_log_id, logs.messageid, logs.status, logs.errormessage)

            logger.info(f"✓ Email log inserted successfully", extra={
                "email_log_id": logs.email_log_id,
                "messageid": logs.messageid,
                "status": logs.status
            })
            return JSONResponse(status_code=200, content={"message": "Data inserted successfully"})

        except Exception as e:
            logger.error(f"Error inserting email log: {str(e)}", exc_info=True)
            raise HTTPException(status_code=500, detail=f"Database error: {str(e)}")




@app.post("/azure_insert_mail_body")
async def azure_insert_mail_body(ebody : EmailBody, db = Depends(get_db)):
    """
    API endpoint to insert email body details into the tables.
    """
    from helpers.dbHelper.azureExecuteQuery import insert_mail_body_db
    
    with LogContext(logger, "insert_mail_body", messageid=ebody.messageid, usecase=ebody.usecase, app_module=ebody.module):
        try:
            insert_mail_body_db(db, ebody.id, ebody.messageid, ebody.conversationid, ebody.hasattachments, ebody.subject,
            ebody.importance, ebody.ishtml, ebody.sender, ebody.torecipients, ebody.ccrecipients, 
            ebody.bccrecipients, ebody.usecase, ebody.module, ebody.email_body_id, ebody.bodypreview, ebody.body)

            logger.info(f"✓ Mail body inserted successfully", extra={
                "messageid": ebody.messageid,
                "usecase": ebody.usecase,
                "app_module": ebody.module,
                "has_attachments": ebody.hasattachments
            })
            return JSONResponse(status_code=200, content={"message": "Data inserted successfully"})

        except Exception as e:
            logger.error(f"Error inserting mail body: {str(e)}", exc_info=True)
            raise HTTPException(status_code=500, detail=f"Database error: {str(e)}")


@app.post("/azure_email_attachments")
async def azure_email_attachments(eattach: EmailAttachment, db = Depends(get_db)):
    """
    API endpoint to insert email_attachments into the tables.
    """
    from helpers.dbHelper.azureExecuteQuery import insert_from_email_attachments_db
    
    with LogContext(logger, "insert_email_attachments", messageid=eattach.messageid, attachment_name=eattach.attachment_name):
        try:
            insert_from_email_attachments_db(db, eattach.email_attachment_id, eattach.messageid, 
            eattach.attachment_name, eattach.attachment_path)

            logger.info(f"✓ Email attachment inserted successfully", extra={
                "email_attachment_id": eattach.email_attachment_id,
                "messageid": eattach.messageid,
                "attachment_name": eattach.attachment_name
            })
            return JSONResponse(status_code=200, content={"message": "Data inserted successfully"})

        except Exception as e:
            logger.error(f"Error inserting email attachment: {str(e)}", exc_info=True)
            raise HTTPException(status_code=500, detail=f"Database error: {str(e)}")


@app.post("/azure_llm_response")
async def azure_llm_response(llm: LLMResponse, db = Depends(get_db)):
    """
    API endpoint to insert llm_response into the tables.
    """
    from helpers.dbHelper.azureExecuteQuery import insert_from_llm_response_db
    
    with LogContext(logger, "insert_llm_response", messageid=llm.messageid, query_type=llm.query_type):
        try:
            insert_from_llm_response_db(db, llm.llm_response_id, llm.messageid, llm.query_type, llm.response)

            logger.info(f"✓ LLM response inserted successfully", extra={
                "llm_response_id": llm.llm_response_id,
                "messageid": llm.messageid,
                "query_type": llm.query_type,
                "response_length": len(llm.response) if llm.response else 0
            })
            return JSONResponse(status_code=200, content={"message": "Data inserted successfully"})

        except Exception as e:
            logger.error(f"Error inserting LLM response: {str(e)}", exc_info=True)
            raise HTTPException(status_code=500, detail=f"Database error: {str(e)}")



@app.post("/login")
async def login(user: Login, db = Depends(get_db)):
    """
    API endpoint to check user credentials for login.
    Enhanced with comprehensive Azure Application Insights logging.
    """
    endpoint_logger = get_logger(f"{__name__}.login")
    request_id = str(uuid.uuid4())[:8]
    
    endpoint_logger.info(
        "Login attempt initiated",
        extra={
            "request_id": request_id,
            "email": user.EmailId,
            "endpoint": "/login"
        }
    )
    
    from helpers.dbHelper.login import fetch_user_by_email, verify_password
    
    try:
        # Use LogContext for database operation tracking
        with LogContext(
            endpoint_logger, 
            "fetch_user_from_database",
            request_id=request_id,
            email=user.EmailId
        ):
            user_data = fetch_user_by_email(db, user.EmailId)
        
        if not user_data or len(user_data) == 0:
            endpoint_logger.warning(
                "Login failed: Invalid credentials",
                extra={
                    "request_id": request_id,
                    "email": user.EmailId,
                    "reason": "user_not_found"
                }
            )
            raise HTTPException(status_code=401, detail="Invalid email or password")

        # Extract the first user record from the list
        user_record = user_data[0]

        # Access relevant fields
        stored_password_hash = user_record['password']
        user_email = user_record['emailid']
        user_role = user_record['role']

        # Verify password
        with LogContext(
            endpoint_logger,
            "verify_password",
            request_id=request_id,
            email=user_email
        ):
            verify_password(user.Password, stored_password_hash)

        # Successful login
        endpoint_logger.info(
            "Login successful",
            extra={
                "request_id": request_id,
                "email": user_email,
                "role": user_role,
                "status": "success"
            }
        )
        
        return {
            "message": "Login successful",
            "user": {
                "email": user_email,
                "role": user_role,
            },
        }

    except HTTPException as e:
        endpoint_logger.error(
            f"Login failed: {e.detail}",
            extra={
                "request_id": request_id,
                "email": user.EmailId,
                "status_code": e.status_code,
                "error_type": "http_exception"
            }
        )
        raise
    except Exception as e:
        endpoint_logger.error(
            f"Unexpected error during login: {str(e)}",
            extra={
                "request_id": request_id,
                "email": user.EmailId,
                "error_type": "unexpected_exception"
            },
            exc_info=True
        )
        raise HTTPException(status_code=500, detail="Internal server error")

@app.post("/register")
async def register(user: Login, db = Depends(get_db)):
    """
    API endpoint to create a user and insert details into the database.
    """
    from helpers.dbHelper.login import fetch_user_by_email, insert_new_user, hash_password
    
    with LogContext(logger, "user_registration", email=user.EmailId):
        try:
            logger.info(f"Registration attempt", extra={"email": user.EmailId})
            
            if fetch_user_by_email(db, user.EmailId):
                logger.warning(f"Registration failed: email already exists", extra={"email": user.EmailId})
                raise HTTPException(status_code=400, detail="Email ID already registered")
            
            hashed_password = hash_password(user.Password)
            insert_new_user(db, user.EmailId, hashed_password, user.role, user.usecase)

            logger.info(f"✓ User registered successfully", extra={
                "email": user.EmailId,
                "role": user.role,
                "usecase": user.usecase
            })
            return {"message": "User created successfully", "user": {"email": user.EmailId}}

        except HTTPException:
            raise
        except Exception as e:
            logger.error(f"Unexpected error during registration: {str(e)}", exc_info=True)
            raise HTTPException(status_code=500, detail="Internal server error")

@app.get("/email_details", response_model=dict)
async def get_email_details(
    id: str = Query(..., description="The ID of the email message to retrieve"),
    db = Depends(get_db),
):
    """
    API endpoint to fetch email details and body based on message_id from the emails and email_body tables.
    """
    from helpers.dbHelper.emails import get_email_details_from_db
    
    with LogContext(logger, "get_email_details", email_id=id):
        try:
            email_details = get_email_details_from_db(db, id)

            if not email_details:
                logger.warning(f"Email not found", extra={"email_id": id})
                raise HTTPException(status_code=404, detail="Email not found")

            logger.info(f"✓ Email details fetched successfully", extra={"email_id": id})
            return JSONResponse(status_code=200, content=email_details)

        except HTTPException:
            raise
        except Exception as e:
            logger.error(f"Error fetching email details: {str(e)}", exc_info=True)
            raise HTTPException(status_code=500, detail=f"Database error: {str(e)}")



@app.get("/emails")
async def get_emails(
    to_recipients: str = Query(..., description="Recipient email address"),
    usecase: str = Query(..., description="Usecase"),
    module: str = Query(..., description="Module"),
    search: Optional[str] = Query('', description="Search term for global search"),
    sender: Optional[str] = Query('', description="Sender email address"),
    subject: Optional[str] = Query('', description="Email subject"),
    page: int = Query(1, description="Page number for pagination"),
    limit: int = Query(10, description="Number of results per page"),
    status: Optional[str] = Query('', description="Email status"),
    db = Depends(get_db),
):
    """
    API endpoint to fetch email data based on specific conditions with search and pagination.
    """
    from helpers.dbHelper.emails import get_emails_from_db
    
    page += 1
    offset = (page - 1) * limit
    
    with LogContext(logger, "get_emails", usecase=usecase, app_module=module, page=page, limit=limit):
        try:
            logger.info(f"Fetching emails", extra={
                "to_recipients": to_recipients,
                "usecase": usecase,
                "app_module": module,
                "page": page,
                "limit": limit,
                "search": search if search else None,
                "status": status if status else None
            })
            
            rows = get_emails_from_db(db, to_recipients, usecase, module, search, sender, subject, status, offset, limit)

            result_count = len(rows) if isinstance(rows, list) else 0
            logger.info(f"✓ Emails fetched successfully", extra={
                "result_count": result_count,
                "page": page,
                "offset": offset
            })
            return rows

        except Exception as e:
            logger.error(f"Error fetching emails: {str(e)}", exc_info=True)
            raise HTTPException(status_code=500, detail=f"Database error: {str(e)}")
    
@app.post("/feedback")
async def feedback(annotated: AnnotatedData, db = Depends(get_db)):
    """
    API endpoint to insert feedback data into the Annotated_Data table.
    """
    from helpers.dbHelper.emails import captureFeedback
    
    with LogContext(logger, "capture_feedback", email_id=annotated.emailId, category=annotated.category):
        try:
            captureFeedback(db, annotated=annotated)
            
            logger.info(f"✓ Feedback captured successfully", extra={
                "id": annotated.id,
                "email_id": annotated.emailId,
                "category": annotated.category,
                "status": annotated.status
            })
            return {"message": "Record created successfully"}
            
        except Exception as e:
            logger.error(f"Error capturing feedback: {str(e)}", exc_info=True)
            raise HTTPException(status_code=500, detail=f"Unexpected error: {str(e)}")

@app.post("/accuracy")
def get_metrics(accuracy: Accuracy, db = Depends(get_db)):
    """
    API endpoint to calculate accuracy, precision, recall, and F1-score for each category.
    """
    from helpers.dbHelper.accuracy import get_data_for_nfr
    from sklearn.metrics import classification_report
    from datetime import datetime
    import urllib.parse 
    import pytz 
    
    with LogContext(logger, "calculate_accuracy_metrics", usecase=accuracy.usecase, app_module=accuracy.module):
        try:
            logger.info("Accuracy calculation initiated", extra={
                "usecase": accuracy.usecase,
                "module": accuracy.module,
                "from_date": accuracy.from_date,
                "to_date": accuracy.to_date
            })
            
            # Decode and process dates
            from_date_str = urllib.parse.unquote(accuracy.from_date)
            to_date_str = urllib.parse.unquote(accuracy.to_date)

            # Ensure proper date formatting and conversion to UTC
            from_date = datetime.strptime(from_date_str, "%Y-%m-%d %H:%M:%S.%f") if '.' in from_date_str else datetime.strptime(from_date_str, "%Y-%m-%d %H:%M:%S")
            to_date = datetime.strptime(to_date_str, "%Y-%m-%d %H:%M:%S.%f") if '.' in to_date_str else datetime.strptime(to_date_str, "%Y-%m-%d %H:%M:%S")

            local_timezone = pytz.timezone("America/New_York")
            from_date_utc = local_timezone.localize(from_date).astimezone(pytz.utc)
            to_date_utc = local_timezone.localize(to_date).astimezone(pytz.utc)

            results = get_data_for_nfr(db, accuracy, from_date_utc, to_date_utc)

            if not results:
                raise HTTPException(status_code=404, detail="No data found for the specified date range.")

            predicted = []
            actual = []
            category_predictions = {}

            for row in results:
                if not isinstance(row, dict) or "predicted" not in row or "actual" not in row:
                    print(f"Skipping invalid row format: {row}")
                    continue  # Skip if row does not have expected keys

                try:
                    predicted_json = json.loads(row["predicted"]) if isinstance(row["predicted"], str) else {}
                except json.JSONDecodeError as e:
                    print(f"JSON decoding error: {row['predicted']} - {e}")
                    continue  # Skip invalid JSON

                predicted_category = predicted_json.get("result", {}).get("category", "").strip().lower()
                actual_category = row["actual"].strip().lower() if isinstance(row["actual"], str) else ""

                if not predicted_category or not actual_category:
                    print(f"Skipping row due to missing category: predicted='{predicted_category}', actual='{actual_category}'")
                    continue  # Skip if category is missing

                predicted.append(predicted_category)
                actual.append(actual_category)

                # Track predictions for each category
                if predicted_category not in category_predictions:
                    category_predictions[predicted_category] = {"correct": 0, "total": 0}

                category_predictions[predicted_category]["total"] += 1
                if actual_category == predicted_category:
                    category_predictions[predicted_category]["correct"] += 1

            # Check if we have valid predictions
            if not predicted or not actual:
                print("No valid predictions. Returning empty metrics.")
                return {"total": len(results), "accuracy": 0.0, "metrics": []}

            # Generate classification report
            report = classification_report(actual, predicted, output_dict=True, zero_division=0)

            # Ensure classification report generated valid results
            metrics = []
            for category, data in report.items():
                if category not in ["accuracy", "macro avg", "weighted avg"] and isinstance(data, dict):
                    total = category_predictions.get(category, {"correct": 0, "total": 0})["total"]
                    correct = category_predictions.get(category, {"correct": 0, "total": 0})["correct"]
                    accuracy_score = correct / max(1, total)  # Avoid division by zero

                    metrics.append({
                        "category": category,
                        "precision": round(data.get("precision", 0), 4),
                        "recall": round(data.get("recall", 0), 4),
                        "f1_score": round(data.get("f1-score", 0), 4),
                        "accuracy": round(accuracy_score, 4),
                    })

            # Ensure overall accuracy is calculated correctly
            final_accuracy = round(report.get("accuracy", 0), 4) if "accuracy" in report else 0.0

            # Return final output
            output = {
                "total": len(results),
                "accuracy": final_accuracy,
                "metrics": metrics
            }
            
            logger.info("✓ Accuracy calculation completed", extra={
                "total_processed": len(results),
                "valid_predictions": len(predicted),
                "overall_accuracy": final_accuracy,
                "category_count": len(metrics)
            })

            return output

        except Exception as e:
            logger.error(f"Error in accuracy metrics endpoint: {str(e)}", exc_info=True)
            raise HTTPException(status_code=500, detail=f"Unexpected error: {str(e)}")


# HTML to text conversion
@app.post("/html2text")
async def html2text(request: HtmlRequest):
    with LogContext(logger, "html_to_text_conversion", content_length=len(request.html) if request.html else 0):
        try:
            html_content = request.html
            if not html_content:
                raise HTTPException(status_code=400, detail="Invalid HTML content")
            
            email_text = extract_para_message(html_content)
            masked_email = mask_sensitive_data(mask_credit_card(email_text))

            logger.info("✓ HTML to text conversion completed", extra={"result_length": len(masked_email)})
            return {"result": masked_email}
        except Exception as e:
            logger.error(f"Error in html2text: {str(e)}", exc_info=True)
            raise HTTPException(status_code=500, detail=str(e))
    
@app.post("/v2/html2text")
async def html2text(request: HtmlRequestV2):
    logger.info("V2 html2text initiated")

    try:
        # Extract HTML content and subject from the request
        html_content = request.html
        subject = request.subject

        # Validate the input
        if not html_content:
            raise HTTPException(status_code=400, detail="Please pass valid HTML content in the request body")
        
        if not subject:
            raise HTTPException(status_code=400, detail="Please pass a subject in the request body")

        # Process the HTML content
        email_text = extract_para_message(html_content=html_content)
        
        # Combine subject and body text
        email_text = f"{subject} {email_text}"

        # Mask sensitive data in the email content
        masked_email = mask_credit_card(email_text)
        masked_email = mask_sensitive_data(masked_email)

        # Log the success
        logger.info(f"Processed email content for subject: {subject}")

        # Return the masked content as a JSON response
        return {"result": masked_email}

    except HTTPException as http_ex:
        # Handle HTTP exceptions separately
        logger.error(f"HTTP Exception occurred: {http_ex.detail}", exc_info=True)
        raise http_ex

    except Exception as e:
        # General exception handling with logging
        logger.error(f"Error processing data: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Internal Server Error")
    
@app.post("/masking")
async def masking(request: TextMail):
    try:
        from helpers.htmlHelper import mask_sensitive_data, mask_credit_card
        logger.info("masking initiated")
        if not request.text_mail:
            return HTTPException(
                "Please pass valid HTML content in the request body",
                status_code=400,
            )
        masked_email = mask_credit_card(request.text_mail)
        masked_email = mask_sensitive_data(masked_email)
        # Return the result as JSON response
        return JSONResponse(status_code=200, content={"result": masked_email})
    except Exception as e:
        logger.error(f"Error processing data: {e}", exc_info=True)
        return HTTPException(status_code=500, detail=str(e))

@app.post("/extractbrn")
async def extractbrn(request: TextMail):
    try:
        logger.info("Extract Booking reference number called")

        # Check if the request contains text_mail
        if not request.text_mail:
            raise HTTPException(
                status_code=400, 
                detail="Please pass valid content in the request body"
            )

        # Extract BRN using the helper function
        from helpers.extraction import extract_brn
        result = extract_brn(request.text_mail)

        # Return the result as a JSON response
        logger.info(f"Extracted BRN: {result}")
        return JSONResponse(status_code=200, content={"BRN": result})

    except HTTPException as http_ex:
        # Log and raise HTTP exceptions separately for better traceability
        logger.error(f"HTTP Exception occurred: {http_ex.detail}", exc_info=True)
        raise http_ex

    except Exception as e:
        # Catch all other exceptions and log them
        logger.error(f"Error processing data: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Internal Server Error")
    
@app.post("/extractbody")
async def extractbody(request: str):
    try:
        logger.info("Extract body")
        from helpers.htmlHelper import extract_email_body
        logger.info("extract_email_body initiated")
        if not request.html:
            return HTTPException(
                "Please pass valid HTML content in the request body",
                status_code=400,
            )
        result = extract_email_body(html_content=request)
        # Return the result as JSON response
        return JSONResponse(status_code=200, content={"result": result})
    except Exception as e:
        logger.error(f"Error processing data: {e}", exc_info=True)
        return HTTPException(status_code=500, detail=str(e))

@app.post("/stt")
async def speechtext(request: BlobPathRequest):
    """Endpoint to process speech-to-text."""
    from helpers.speechHelper import download_blob_audio, call_speech_api
    try:
        logger.info("Speech-to-text conversion initiated", extra={"blob_path": request.blob_file_path})
        
        # Step 1: Download audio from Azure Blob Storage
        audio_tmp_data = download_blob_audio(request.blob_file_path)

        # Step 2: Send the audio data to Azure Speech API for transcription
        transcription_result = call_speech_api(audio_tmp_data, request.blob_file_path)
        try:
            os.remove(audio_tmp_data)
        except: 
            pass
        
        logger.info("✓ Speech-to-text conversion completed", extra={
            "blob_path": request.blob_file_path,
            "transcription_length": len(transcription_result) if transcription_result else 0
        })
        
        # Return the transcription result
        return JSONResponse(content={"result": transcription_result}, status_code=200)
    except HTTPException as e:
        # Handle known errors (like Blob download failure or API call failure)
        logger.error(f"Speech-to-text error: {str(e)}", exc_info=True)
        return HTTPException(status_code=500, detail=str(e))

@app.post("/dspyclassification")
async def dspyclassification(request: EmailText):
    """Endpoint to process classification ActivitySubType."""
    from helpers.dspy.preprocessing import data_preprocess
    from helpers.dspy.prediction import getprediction
    try:
        logger.info("DSPy classification initiated", extra={"email_length": len(request.email_text)})
        
        res_data = data_preprocess(request.email_text)
        classification_result = await getprediction(res_data)
        
        logger.info("✓ DSPy classification completed", extra={
            "email_length": len(request.email_text),
            "classification_result": str(classification_result)[:200]  # Truncate for logging
        })
        
        return JSONResponse(content={"result": classification_result}, status_code=200)
    except HTTPException as e:
        logger.error(f"DSPy classification error: {str(e)}", exc_info=True)
        return HTTPException(status_code=500, detail=str(e))

@app.post("/srclassification")
async def srclassification(request: EmailText):
    """Endpoint to process SR classification."""
    from helpers.dspy.preprocessing import data_preprocess
    from helpers.dspy.prediction import getpredictionSRType
    try:
        logger.info("SR classification initiated", extra={"email_length": len(request.email_text)})
        
        res_data = data_preprocess(request.email_text)
        classification_result = await getpredictionSRType(res_data)
        
        logger.info("✓ SR classification completed", extra={
            "email_length": len(request.email_text),
            "classification_result": str(classification_result)[:200]  # Truncate for logging
        })
        
        return JSONResponse(content={"result": classification_result}, status_code=200)
    except HTTPException as e:
        logger.error(f"SR classification error: {str(e)}", exc_info=True)
        return HTTPException(status_code=500, detail=str(e))

@app.post("/dspyevaluation")
async def dspy(file: UploadFile = File(...)):
    from helpers.dspy.preprocessing import read_file_matrix, create_the_classification_category
    from helpers.dspy.evaluation import evaluate_matrix
    # Create a temporary file with a .xlsx suffix
    with NamedTemporaryFile(delete=False, suffix=".xlsx") as temp_file:
        # Read the file in chunks and write to the temporary file
        content = await file.read()
        temp_file.write(content)
        # Get the path of the temporary file
        temp_file_path = temp_file.name
    # Now, you can read the file (assuming it's an Excel file using pandas)
    try:
        # Read the Excel file into a pandas DataFrame (assuming it's an Excel file)
        class_dataset = read_file_matrix(temp_file_path)
        predicted_category_data = create_the_classification_category(class_dataset)
        evaluate_matrix = evaluate_matrix(predicted_category_data)
        # print(class_dataset)
        # Process the DataFrame (as an example, let's just return the shape)
        return {"data": "results"}
    except Exception as e:
        logger.error(f"Error in dspyevaluation: {e}")
        raise RuntimeError("dspyevaluation") from e
    finally:
        # Delete the temporary file after processing (optional cleanup)
        if os.path.exists(temp_file_path):
            os.remove(temp_file_path)

# Helper function to process the toRecipients field (split into individual emails)
def process_recipients(recipients: str) -> List[str]:
    """
    Splits the `toRecipients` field into individual email addresses.
    Supports both comma and semicolon as delimiters.
    """
    # Split by both semicolon and comma, and strip any extra whitespace
    return [email.strip() for email in recipients.replace(";", ",").split(",")]

@app.post("/upload-file")
def uploadFile(UploadFile: UploadFile):
    try:
        from helpers.smb import create_file_in_smb
        
        # Log incoming request
        logger.info(f"Upload request received for file: {UploadFile.filePath}")
        
        # Validate inputs
        if not UploadFile.filePath:
            logger.error("File path is missing")
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="File path is required"
            )
        
        if not UploadFile.fileContent:
            logger.error("File content is missing")
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="File content is required"
            )
        
        # Get SMB details
        share_path = os.environ.get("SMB_Path")
        username = os.environ.get("SMB_UserName")
        password = os.environ.get("SMB_Password")
        
        # Validate environment variables
        if not all([share_path, username, password]):
            logger.error("SMB configuration missing in environment variables")
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="SMB configuration is incomplete"
            )
        
        logger.info(f"Attempting to upload to SMB: {share_path}{UploadFile.filePath}")
        
        # Upload file
        create_file_in_smb(share_path, username, password, UploadFile.filePath, UploadFile.fileContent)
        
        logger.info(f"File uploaded successfully: {UploadFile.filePath}")
        
        return {
            "status": "success",
            "message": "File uploaded successfully",
            "file_path": UploadFile.filePath
        }
        
    except HTTPException:
        # Re-raise HTTP exceptions as-is
        raise
    except Exception as e:
        # Log the full error with traceback
        error_msg = f"Error uploading file: {str(e)}"
        logger.error(error_msg)
        logger.error(f"Traceback: {traceback.format_exc()}")
        
        # Return proper HTTP error
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to upload file: {str(e)}"
        )

@app.post("/upload-file-gr")
def uploadFile(UploadFile: UploadFile):
    try:
        from helpers.smb import create_file_in_smb
        logger.info("GR file upload initiated", extra={"file_path": UploadFile.filePath})
        
        # Replace with your SMB details
        share_path = os.environ.get("GR_SMB_Path")
        username = os.environ.get("SMB_UserName")
        password = os.environ.get("SMB_Password")
        create_file_in_smb(share_path, username, password, UploadFile.filePath, UploadFile.fileContent)
        
        logger.info("✓ File uploaded successfully to GR SMB", extra={"file_path": UploadFile.filePath})
        
        return {"status": "success", "message": "File uploaded successfully", "file_path": UploadFile.filePath}
    except Exception as e:
        logger.error(f"Error in uploading file to GR: {str(e)}", exc_info=True)
        raise RuntimeError(f"Failed to upload file") from e
##############################################################################################
#CALENDY API 
@app.post("/upload-file-cal")
def uploadFile(UploadFile: UploadFile):
    try:
        from helpers.smb import create_file_in_smb
        logger.info("Calendar file upload initiated", extra={"file_path": UploadFile.filePath})
        
        # Replace with your SMB details
        share_path = os.environ.get("CAL_SMB_Path")
        username = os.environ.get("SMB_UserName")
        password = os.environ.get("SMB_Password")
        create_file_in_smb(share_path, username, password, UploadFile.filePath, UploadFile.fileContent)
        
        logger.info("✓ File uploaded successfully to Calendar SMB", extra={"file_path": UploadFile.filePath})
        
        return {"status": "success", "message": "File uploaded successfully", "file_path": UploadFile.filePath}
    except Exception as e:
        logger.error(f"Error in uploading file to Calendar: {str(e)}", exc_info=True)
        raise RuntimeError(f"Failed to upload file") from e

@app.post("/upload-audio-file")
def uploadAudioFile(UploadFile: UploadFile):
    try:
        from helpers.smb import create_audio_file_in_smb
        
        # Log incoming request
        logger.info(f"Audio upload request received for file: {UploadFile.filePath}")
        
        # Validate inputs
        if not UploadFile.filePath:
            logger.error("Audio file path is missing")
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Audio file path is required"
            )
        
        if not UploadFile.fileContent:
            logger.error("Audio file content is missing")
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Audio file content is required"
            )
        
        # Get SMB details
        share_path = os.environ.get("SMB_Path")
        username = os.environ.get("SMB_UserName")
        password = os.environ.get("SMB_Password")
        
        # Validate environment variables
        if not all([share_path, username, password]):
            logger.error("SMB configuration missing in environment variables")
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="SMB configuration is incomplete"
            )
        
        logger.info(f"Attempting to upload audio file to SMB: {share_path}{UploadFile.filePath}")
        
        # Upload audio file
        create_audio_file_in_smb(share_path, username, password, UploadFile.filePath, UploadFile.fileContent)
        
        logger.info(f"Audio file uploaded successfully: {UploadFile.filePath}")
        
        return {
            "status": "success",
            "message": "Audio file uploaded successfully",
            "file_path": UploadFile.filePath
        }
        
    except HTTPException:
        # Re-raise HTTP exceptions as-is
        raise
    except Exception as e:
        # Log the full error with traceback
        error_msg = f"Error uploading audio file: {str(e)}"
        logger.error(error_msg)
        logger.error(f"Traceback: {traceback.format_exc()}")
        
        # Return proper HTTP error
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to upload audio file: {str(e)}"
        )

@app.post("/upload-attachment-file")
def uploadFile(UploadFile: UploadFile):
    try:
        from helpers.smb import upload_attachments_to_smb
        # Replace with your SMB details
        share_path = os.environ.get("SMB_Path")
        username = os.environ.get("SMB_UserName")
        password = os.environ.get("SMB_Password")
        upload_attachments_to_smb(share_path, username, password, UploadFile.filePath, UploadFile.fileContent)
    except Exception as e:
            logger.error(f"Error in uploading attachment file: {str(e)}")
            raise RuntimeError(f"Failed to upload attachment file") from e

@app.post("/upload-attach-file-gr")
def uploadFile(UploadFile: UploadFile):
    try:
        from helpers.smb import upload_attachments_to_smb
        # Replace with your SMB details
        share_path = os.environ.get("GR_SMB_Path")
        username = os.environ.get("SMB_UserName")
        password = os.environ.get("SMB_Password")
        upload_attachments_to_smb(share_path, username, password, UploadFile.filePath, UploadFile.fileContent)
    except Exception as e:
            logger.error(f"Error in uploading file: {str(e)}")
            raise RuntimeError(f"Failed to upload file") from e


@app.post("/read-file")
def ReadFile(downloadFile: DownloadFile):
    try:
        from helpers.smb import read_file_in_smb
        # Replace with your SMB details
        share_path = os.environ.get("SMB_Path")
        username = os.environ.get("SMB_UserName")
        password = os.environ.get("SMB_Password")
        return read_file_in_smb(share_path, username, password, downloadFile.filePath)
    except Exception as e:
            logger.error(f"Error in uploading file: {str(e)}")
            raise RuntimeError(f"Failed to upload file") from e

# Define the POST endpoint to process emails and return the report
@app.post("/process_emails")
async def process_emails(
    noOfProcess: List[EmailItem] = Body(...),
    noOfSuccess: List[EmailItem] = Body(...),
    noOfFailure: List[EmailItem] = Body(...),
):
    """
    Processes the input lists of emails and generates a report with counts of processed, successful,
    and failed emails for each recipient.
    """
    # Create a dictionary to hold counts for each email
    email_counts = defaultdict(lambda: {"processed": 0, "success": 0, "failure": 0})

    def aggregate_counts(email_list: List[EmailItem], count_key: str):
        """
        Aggregates counts for a given list of emails.

        Args:
            email_list (List[EmailItem]): List of email items to process.
            count_key (str): The key to increment in the count dictionary ("processed", "success", "failure").
        """
        try:

            for email_item in email_list:
                recipients = process_recipients(email_item.toRecipients)
                for recipient in recipients:
                    email_counts[recipient][count_key] += 1
            logger.info(f"Successfully aggregated counts for {count_key}.")
        except Exception as e:
            logger.error(f"Error aggregating counts for {count_key}: {str(e)}")
            raise RuntimeError(f"Failed to aggregate counts for {count_key}") from e
    try:

        # Aggregate counts for processed, successful, and failed emails
        aggregate_counts(noOfProcess, "processed")
        aggregate_counts(noOfSuccess, "success")
        aggregate_counts(noOfFailure, "failure")

        # Generate the final report as a list of EmailReport objects with individual emails
        report = [
            {
                "email": email,
                "EmailProcessed": counts["processed"],
                "EmailSuccess": counts["success"],
                "EmailFailure": counts["failure"]
            }
            for email, counts in email_counts.items()
        ]
        
        return report
    
    except Exception as e:
        logger.error(f"Error during email processing: {str(e)}")
        raise RuntimeError("Failed to process emails") from e


# =============================================================================
# TIMEZONE CONVERSION ENDPOINT
# =============================================================================

@app.post("/convert-timezone")
def convert_timezone_to_pst_endpoint(request: TimezoneConversionRequest):
    """
    Convert ANY global timezone to PST (Pacific Standard Time) ONLY.
    
    **Target Timezone**: ALWAYS America/Los_Angeles (PST/PDT)
    
    **Example Input Format:**  
    ```
    {
        "datetime_str": "10:00am - Monday, October 28, 2025 (Central Time)"
    }
    ```
    
    **Features:**
    - Auto-detects SOURCE timezone from user-friendly names
    - ALWAYS converts to PST (America/Los_Angeles)
    - Automatically handles daylight saving time (PST vs PDT)
    
    **Supported Source Timezone Formats:**
    - Abbreviations: EST, CST, MST, PST, IST, JST, etc.
    - Full names: "Central Time", "India Standard Time", etc.
    - IANA identifiers: "America/Chicago", "Asia/Kolkata", etc.
    """
    import time
    request_id = str(uuid.uuid4())[:8]
    
    with LogContext(logger, "timezone_conversion", request_id=request_id, datetime_input=request.datetime_str[:50]):
        start_time = time.time()
        
        try:
            # Validate format first
            if not validate_datetime_format(request.datetime_str):
                logger.error(f"Invalid datetime format provided: {request.datetime_str}")
                raise HTTPException(
                    status_code=400,
                    detail="Invalid datetime format. Expected: '10:00am - Monday, October 10, 2025 (Central Time)'"
                )
            
            # Perform conversion to PST (using the corrected function name)
            result = convert_timezone_to_pst(datetime_str=request.datetime_str)
            
            processing_time_ms = int((time.time() - start_time) * 1000)
            logger.info(f"✓ Timezone conversion to PST completed", extra={
                "request_id": request_id,
                "processing_time_ms": processing_time_ms,
                "source_timezone": result.get("source_timezone_iana"),
                "converted_datetime": result.get("converted_datetime_pst")
            })
            
            return result
            
        except ValueError as ve:
            logger.error(f"ValueError in timezone conversion: {str(ve)}", exc_info=True)
            raise HTTPException(
                status_code=400,
                detail=str(ve)
            )
        except Exception as e:
            logger.error(f"Unexpected error in timezone conversion: {str(e)}", exc_info=True)
            raise HTTPException(
                status_code=500,
                detail=f"Conversion error: {str(e)}"
            )


# =============================================================================
# EMAIL CLASSIFICATION ENDPOINT
# =============================================================================
@app.post("/classify-email", response_model=EmailClassificationResponse)
async def classify_email(request: EmailClassificationRequest):
    """
    Classify email content as Sales/Service with priority assignment.
    Enhanced with comprehensive Azure Application Insights logging.
    
    **Category Options:**
    - "Sales": Revenue-generating inquiries
    - "Service": Customer support for existing bookings
    - "" (empty): Marketing, spam, vendor emails, etc.
    
    **Priority Options (for Sales):**
    - "ASAP": Book another cruise requests
    - "HIGH": Upgrades, cancellations, itinerary questions, payment ready
    - "MEDIUM": Hotels, transfers, flights, insurance inquiries
    
    **Priority for Service:**
    - "LOW": All service requests get LOW priority
    
    **Priority for Empty String:**
    - "": No priority assigned
    
    Args:
        request: EmailClassificationRequest with email content
        
    Returns:
        EmailClassificationResponse: Classification with category, priority, and confidence
    """
    endpoint_logger = get_logger(f"{__name__}.classify_email")
    request_id = str(uuid.uuid4())[:8]
    
    # Start timing
    import time
    start_time = time.time()
    
    endpoint_logger.info(
        "Email classification request received",
        extra={
            "request_id": request_id,
            "endpoint": "/classify-email",
            "content_length": len(request.result) if request.result else 0
        }
    )
    
    try:
        # Validate input
        if not request.result or not request.result.strip():
            endpoint_logger.warning(
                "Email classification failed: Empty content",
                extra={
                    "request_id": request_id,
                    "error": "empty_content"
                }
            )
            raise HTTPException(
                status_code=400, 
                detail="Email content cannot be empty"
            )
        
        # Perform classification
        with LogContext(
            endpoint_logger,
            "classify_email_content",
            request_id=request_id,
            content_length=len(request.result)
        ):
            classification_result = await classify_email_content(request.result)
        
        # Calculate duration
        duration_ms = int((time.time() - start_time) * 1000)
        
        # Log successful classification
        endpoint_logger.info(
            "Email classification completed",
            extra={
                "request_id": request_id,
                "category": classification_result.category,
                "priority": classification_result.priority,
                "confidence_score": classification_result.confidence_score,
                "duration_ms": duration_ms,
                "status": "success"
            }
        )
        
        return EmailClassificationResponse(result=classification_result)
        
    except HTTPException:
        raise
    except Exception as e:
        duration_ms = int((time.time() - start_time) * 1000)
        
        endpoint_logger.error(
            f"Email classification error: {str(e)}",
            extra={
                "request_id": request_id,
                "duration_ms": duration_ms,
                "error_type": "classification_exception"
            },
            exc_info=True
        )
        raise HTTPException(
            status_code=500, 
            detail=f"Classification error: {str(e)}"
        )
        
############################

# ============================================
# 1. ADD to Exclusion List
# ============================================
@app.post("/exclusion_list/add")
async def add_exclusion_list(
    request: ExclusionListRequest,
    db = Depends(get_db)
):
    """
    Add single or bulk entries to the exclusion list.
    If company is not provided (null), adds to BOTH HAL and SBN.
    If company is provided, adds only to that company.
    """
    companies_msg = "both HAL and SBN" if request.company is None else request.company
    logger.info(f"Adding to exclusion list: {request.values} for company: {companies_msg}")
    from helpers.dbHelper.azureExecuteQuery import add_to_exclusion_list_db
    
    try:
        result = add_to_exclusion_list_db(
            db, 
            request.values, 
            request.company,
            request.type
        )
        
        if not result:
            raise HTTPException(status_code=500, detail="Failed to add entries")
        
        return JSONResponse(
            status_code=200,
            content={
                "message": "Operation completed",
                "applied_to": companies_msg,
                "data": result[0] if result else {}
            }
        )
    except Exception as e:
        logger.error(f"Error adding to exclusion list: {str(e)}")
        raise HTTPException(status_code=500, detail=f"Database error: {str(e)}")


# ============================================
# 2. GET all Exclusion List entries
# ============================================
@app.get("/exclusion_list/all")
async def get_all_exclusion_list(
    type: str = Query(..., description="Type: PCC or GR"),
    company: Optional[str] = Query(None, description="Company: HAL or SBN (optional, fetches from both if not provided)"),
    db = Depends(get_db)
):
    """
    Fetch all entries from the exclusion list.
    If company is not provided, fetches from BOTH HAL and SBN.
    """
    # Validate and normalize type
    type = type.strip().upper()
    if type not in ['PCC', 'GR']:
        raise HTTPException(status_code=400, detail="Type must be either PCC or GR")
    
    # Validate and normalize company if provided
    if company:
        company = company.strip()
        if company == '':
            company = None
        else:
            company = company.upper()
            if company not in ['HAL', 'SBN']:
                raise HTTPException(status_code=400, detail="Company must be either HAL or SBN")
    
    companies_msg = "both HAL and SBN" if company is None else company
    logger.info(f"Fetching all exclusion list entries for company={companies_msg}, type={type}")
    from helpers.dbHelper.azureExecuteQuery import get_all_exclusion_list_db
    
    try:
        result = get_all_exclusion_list_db(db, company, type)
        
        return JSONResponse(
            status_code=200,
            content={
                "message": "Success",
                "queried_companies": companies_msg,
                "count": len(result) if result else 0,
                "data": result if result else []
            }
        )
    except Exception as e:
        logger.error(f"Error fetching exclusion list: {str(e)}")
        raise HTTPException(status_code=500, detail=f"Database error: {str(e)}")


# ============================================
# 3. REMOVE from Exclusion List
# ============================================
@app.delete("/exclusion_list/remove")
async def remove_exclusion_list(
    request: ExclusionListRequest,
    db = Depends(get_db)
):
    """
    Remove single or bulk entries from the exclusion list (hard delete).
    If company is not provided (null), removes from BOTH HAL and SBN.
    If company is provided, removes only from that company.
    """
    companies_msg = "both HAL and SBN" if request.company is None else request.company
    logger.info(f"Removing from exclusion list: {request.values} for company: {companies_msg}")
    from helpers.dbHelper.azureExecuteQuery import remove_from_exclusion_list_db
    
    try:
        result = remove_from_exclusion_list_db(
            db, 
            request.values, 
            request.company,
            request.type
        )
        
        if not result:
            raise HTTPException(status_code=500, detail="Failed to remove entries")
        
        return JSONResponse(
            status_code=200,
            content={
                "message": "Operation completed",
                "applied_to": companies_msg,
                "data": result[0] if result else {}
            }
        )
    except Exception as e:
        logger.error(f"Error removing from exclusion list: {str(e)}")
        raise HTTPException(status_code=500, detail=f"Database error: {str(e)}")


# ============================================
# 4. CHECK if entries exist
# ============================================
@app.post("/exclusion_list/check")
async def check_exclusion_list(
    request: ExclusionListRequest,
    db = Depends(get_db)
):
    """
    Check if entries are present in the exclusion list.
    If company is not provided (null), checks in BOTH HAL and SBN.
    If company is provided, checks only in that company.
    """
    companies_msg = "both HAL and SBN" if request.company is None else request.company
    logger.info(f"Checking exclusion list for: {request.values} in company: {companies_msg}")
    from helpers.dbHelper.azureExecuteQuery import check_exclusion_list_db
    
    try:
        result = check_exclusion_list_db(
            db, 
            request.values, 
            request.company,
            request.type
        )
        
        return JSONResponse(
            status_code=200,
            content={
                "message": "Success",
                "queried_companies": companies_msg,
                "data": result if result else []
            }
        )
    except Exception as e:
        logger.error(f"Error checking exclusion list: {str(e)}")
        raise HTTPException(status_code=500, detail=f"Database error: {str(e)}")


# ============================================
# 5. Check Email Matching
# ============================================
@app.get("/azure_exclusion_list")
async def azure_exclusion_list(
    emailid: str = Query(..., description="Email ID to check"),
    type: str = Query(..., description="Type: PCC or GR"),
    company: Optional[str] = Query(None, description="Company: HAL or SBN (optional, checks both if not provided)"),
    db = Depends(get_db)
):
    """
    API endpoint to fetch exclusion entries matching the email.
    Checks for exact email, domain (@domain.com), and local-part (user@*) matches.
    If company is not provided (null or empty), checks against BOTH HAL and SBN.
    """
    # Validate and normalize type
    type = type.strip().upper()
    if type not in ['PCC', 'GR']:
        raise HTTPException(status_code=400, detail="Type must be either PCC or GR")
    
    # Validate and normalize company if provided
    if company:
        company = company.strip()
        if company == '':
            company = None
        else:
            company = company.upper()
            if company not in ['HAL', 'SBN']:
                raise HTTPException(status_code=400, detail="Company must be either HAL or SBN")
    
    companies_msg = "both HAL and SBN" if company is None else company
    logger.info(f"Fetching exclusion entry for email: {emailid}, company: {companies_msg}, type: {type}")
    from helpers.dbHelper.azureExecuteQuery import get_exclusion_entry_db
    
    try:
        result = get_exclusion_entry_db(db, emailid, company, type)
        
        return JSONResponse(
            status_code=200,
            content={
                "message": "Success",
                "email": emailid,
                "queried_companies": companies_msg,
                "type": type,
                "matched": len(result) > 0 if result else False,
                "count": len(result) if result else 0,
                "data": result if result else []
            }
        )
    except Exception as e:
        logger.error(f"Error fetching exclusion entry: {str(e)}")
        raise HTTPException(status_code=500, detail=f"Database error: {str(e)}")






# =============================================================================
# THANK YOU EMAIL CLASSIFICATION ENDPOINT
# =============================================================================
@app.post("/classify-thank-you-email", response_model=ThankYouEmailResponse)
async def classify_thank_you_email_endpoint(request: ThankYouEmailRequest):
    """
    Classify email to determine if it's a pure "thank you" acknowledgment requiring no action.
    Enhanced with comprehensive Azure Application Insights logging.
    
    **Purpose:**
    Identifies pure acknowledgment emails from customers that require NO further action
    from Guest Relations agents. These are typically replies to already resolved cases.
    
    **Classification Logic:**
    - ✅ **Thank You Only (true)**: Pure gratitude/acknowledgment with NO questions, requests, 
      feedback, or expectations of follow-up
    - ❌ **Requires Action (false)**: Contains ANY question, request, feedback, suggestion, 
      transition words (however, but), or new information
    
    **Conservative Approach:**
    When uncertain or borderline, the system defaults to "Requires Action" (false).
    It's better to route to agents unnecessarily than to miss emails needing attention.
    
    **Response Fields:**
    - `is_thank_you_only`: Boolean indicating if email is pure acknowledgment
    - `confidence`: Score between 0.0 and 1.0 indicating classification certainty
    - `reasoning`: Concise explanation of the classification decision
    
    **Examples:**
    
    ✅ Thank You Only:
    - "Thank you!"
    - "Thanks so much for your help!"
    - "I appreciate you taking the time to respond. Have a great day!"
    - "Thanks, but this is disappointing." (pure acknowledgment)
    
    ❌ Requires Action:
    - "Thank you! When will I receive the refund?" (question)
    - "Thanks! Can you send me the receipt?" (request)
    - "Thanks! However, I wanted to mention..." (transition word)
    - "Thank you! FYI for management..." (feedback)
    
    Args:
        request: ThankYouEmailRequest with subject, body, and sender
        
    Returns:
        ThankYouEmailResponse: Classification result with is_thank_you_only, confidence, reasoning
    """
    endpoint_logger = get_logger(f"{__name__}.classify_thank_you_email")
    request_id = str(uuid.uuid4())[:8]
    
    # Start timing
    import time
    start_time = time.time()
    
    endpoint_logger.info(
        "Thank you email classification request received",
        extra={
            "request_id": request_id,
            "endpoint": "/classify-thank-you-email",
            "subject_length": len(request.email_subject),
            "body_length": len(request.email_body),
            "sender": request.email_from
        }
    )
    
    try:
        # Validate inputs
        if not request.email_subject.strip():
            endpoint_logger.warning(
                "Thank you classification failed: Empty subject",
                extra={
                    "request_id": request_id,
                    "error": "empty_subject"
                }
            )
            raise HTTPException(
                status_code=400, 
                detail="Email subject cannot be empty"
            )
        
        if not request.email_body.strip():
            endpoint_logger.warning(
                "Thank you classification failed: Empty body",
                extra={
                    "request_id": request_id,
                    "error": "empty_body"
                }
            )
            raise HTTPException(
                status_code=400, 
                detail="Email body cannot be empty"
            )
        
        if not request.email_from.strip():
            endpoint_logger.warning(
                "Thank you classification failed: Empty sender",
                extra={
                    "request_id": request_id,
                    "error": "empty_sender"
                }
            )
            raise HTTPException(
                status_code=400, 
                detail="Email sender cannot be empty"
            )
        
        # Perform classification
        with LogContext(
            endpoint_logger,
            "classify_thank_you_email",
            request_id=request_id,
            subject_length=len(request.email_subject),
            body_length=len(request.email_body)
        ):
            classification_result = await classify_thank_you_email(
                email_subject=request.email_subject,
                email_body=request.email_body,
                email_from=request.email_from
            )
        
        # Calculate duration
        duration_ms = int((time.time() - start_time) * 1000)
        
        # Log successful classification
        endpoint_logger.info(
            "Thank you email classification completed",
            extra={
                "request_id": request_id,
                "is_thank_you_only": classification_result.is_thank_you_only,
                "confidence": classification_result.confidence,
                "reasoning": classification_result.reasoning,
                "duration_ms": duration_ms,
                "status": "success"
            }
        )
        
        return ThankYouEmailResponse(result=classification_result)
        
    except HTTPException:
        raise
    except Exception as e:
        duration_ms = int((time.time() - start_time) * 1000)
        
        endpoint_logger.error(
            f"Thank you email classification error: {str(e)}",
            extra={
                "request_id": request_id,
                "duration_ms": duration_ms,
                "error_type": "thank_you_classification_exception"
            },
            exc_info=True
        )
        raise HTTPException(
            status_code=500, 
            detail=f"Thank you classification error: {str(e)}"
        )



########################################################################################################

# Serve the Next.js index.html
@app.get("/")
def serve_next():
    return FileResponse("out/index.html")
 
# Serve other pages
@app.get("/{path:path}")
def serve_next_pages(path: str):
    file_path = f"/{path}"
    if path == "favicon.ico":
        file_path = f"out/{path}"
    try:
        return FileResponse(file_path)
    except:
        return FileResponse("out/index.html")

############################    



if __name__ == '__main__':
    uvicorn.run('main:app', host='0.0.0.0', port=8000)

