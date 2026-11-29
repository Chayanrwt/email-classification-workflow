"""
Email Classification Helper Module
Handles email classification and priority assignment using AWS Bedrock
"""
"""
Email Classification Helper Module
Handles email classification and priority assignment using AWS Bedrock
"""

import asyncio
import json
import os
from typing import Optional
import boto3
from botocore.config import Config
from pydantic import BaseModel, Field

# Import centralized logger (Azure Application Insights connected)
from helpers.logger import get_logger, LogContext

# Initialize centralized logger - all logs go to Azure Application Insights
logger = get_logger("emailClassification")

# Global Bedrock client instance
_bedrock_client: Optional[boto3.client] = None


class ClassificationResult(BaseModel):
    """Classification result model with priority"""
    category: str = Field(..., description="Classification category: Sales, Service, or empty string")
    confidence_score: float = Field(..., ge=0.0, le=1.0, description="Confidence score between 0.0 and 1.0")
    priority: str = Field(..., description="Priority: ASAP, HIGH, MEDIUM, LOW, or empty string")


def get_fallback_response() -> ClassificationResult:
    """Returns fallback response when AI agent fails"""
    logger.warning("Using fallback classification")
    return ClassificationResult(
        category="",
        confidence_score=0.0,
        priority=""
    )


def parse_classification_response(response_content: str) -> Optional[ClassificationResult]:
    """Parse classification response with validation"""
    try:
        content = response_content.strip()
        
        # Remove markdown code blocks if present
        if content.startswith("```json"):
            content = content.replace("```json", "").replace("```", "").strip()
        elif content.startswith("```"):
            content = content.replace("```", "").strip()
        
        result = json.loads(content)
        
        # Validate required fields
        if "classification" not in result or "confidence" not in result or "priority" not in result:
            logger.error("Missing required fields in response", extra={"response": result})
            return None
        
        # Validate classification
        valid_categories = ["Sales", "Service", ""]
        if result["classification"] not in valid_categories:
            logger.error("Invalid classification", extra={"classification": result["classification"]})
            return None
        
        # Validate priority
        valid_priorities = ["ASAP", "HIGH", "MEDIUM", "LOW", ""]
        if result["priority"] not in valid_priorities:
            logger.error("Invalid priority", extra={"priority": result["priority"]})
            return None
        
        # Validate confidence
        try:
            confidence = float(result["confidence"])
            if not (0.0 <= confidence <= 1.0):
                logger.error("Invalid confidence score", extra={"confidence": confidence})
                return None
        except (ValueError, TypeError):
            logger.error("Invalid confidence value", extra={"confidence_value": result["confidence"]})
            return None
        
        return ClassificationResult(
            category=result["classification"],
            confidence_score=confidence,
            priority=result["priority"]
        )
        
    except json.JSONDecodeError as e:
        logger.error(f"JSON decode error: {str(e)}", exc_info=True)
        return None
    except Exception as e:
        logger.error(f"Unexpected error parsing response: {str(e)}", exc_info=True)
        return None


def initialize_bedrock_client() -> None:
    """Initialize the Bedrock client with boto3"""
    global _bedrock_client
    
    try:
        logger.info("Initializing AWS Bedrock client...")
        
        # Configure boto3 client with custom timeouts
        config = Config(
            region_name=os.getenv("AWS_DEFAULT_REGION", "us-east-1"),
            connect_timeout=10,  # 10 seconds to establish connection
            read_timeout=120,    # 120 seconds to read response (increased for safety)
            retries={
                'max_attempts': 2,
                'mode': 'standard'
            }
        )
        
        # Create Bedrock runtime client
        _bedrock_client = boto3.client(
            service_name='bedrock-runtime',
            region_name=os.getenv("AWS_DEFAULT_REGION", "us-east-1"),
            aws_access_key_id=os.getenv("AWS_ACCESS_KEY_ID"),
            aws_secret_access_key=os.getenv("AWS_SECRET_ACCESS_KEY"),
            config=config
        )
        
        logger.info("AWS Bedrock client initialized successfully")
        
    except Exception as e:
        logger.error(f"Failed to initialize Bedrock client: {str(e)}", exc_info=True)
        raise


def get_bedrock_client() -> boto3.client:
    """Get the initialized Bedrock client instance"""
    global _bedrock_client
    
    if _bedrock_client is None:
        initialize_bedrock_client()
    
    if _bedrock_client is None:
        raise RuntimeError("Failed to initialize Bedrock client")
    
    return _bedrock_client


CLASSIFICATION_PROMPT = """
                You are an expert email categorization agent for Enterprise Operations and Partner Brands brands.
                
                **TASK:** Classify emails into THREE categories (Sales/Service/"") AND assign priority levels.
                
                **INPUT FORMAT:**
                - First line is the email subject
                - After greetings (Hi, Hello, etc.), the email body begins
                - Analyze both subject and body together for context
                
                ═══════════════════════════════════════════════════════════════════
                STEP 1: CLASSIFY INTO CATEGORY
                ═══════════════════════════════════════════════════════════════════
                
                **CATEGORY 1: "Sales" (Revenue-Generating Inquiries)**
                
                **Room/Stateroom:**
                - Upgrading current room/stateroom/suite
                - Adding someone to their current room
                
                **Cruise Booking & Changes:**
                - Canceling current cruise (potential rebooking revenue)
                - Booking additional cruises ("book another cruise", "secure another cruise", "reserve another cruise")
                - Ready to make payment for services
                
                **Future Travel Planning:**
                - Itinerary questions ("What ports does Caribbean cruise stop at?", "Do you have cruises visiting Greece in July?")
                - Hotel bookings ("Can I book hotel through you?", "What hotels do you offer?", "Do you offer hotels in XXX?")
                - Transfer services ("Do you offer transfers?", "What are transfer options?", "Can you help with transfers?")
                - Flight bookings ("Can you book flights?", "How much are flights?", "Can you help with flights?", "Do the flights come with transfers?")
                
                **Insurance & Protection:**
                - CPP/P (HAL brand) or Shield (Partner Brands brands)
                - Trip protection, trip insurance, cancellation protection, cancellation insurance
                
                **Category: Sales → ANY revenue-generating inquiry**
                
                ────────────────────────────────────────────────────────────────────
                
                **CATEGORY 2: "Service" (Customer Support Requests)**
                
                **Check-in & Documentation:**
                - Online Check-in (OLCI) assistance
                
                **Existing Bookings - Hotels:**
                - Questions about already booked hotels ("Does my hotel come with transfers?", "Does my hotel come with breakfast?")
                
                **Existing Bookings - Flights:**
                - Flight service requests (Add frequent flyer number, flight changes, departure times, seat selection)
                - "How do I choose seats?", "Can you add my FF#", "Did my flights change?", "What time do my flights depart?", "Do I have seats?"
                
                **Existing Bookings - Transfers:**
                - Transfer logistics ("What time is my airport transfer?", "How do I find my transfer?", "Where do I catch the transfer?")
                
                **Existing Cruise Confirmations:**
                - Cruise confirmation requests ("Can you confirm port arrival times for my cruise next week?", "Has the itinerary changed?")
                
                **Discount Programs & Preferences:**
                - AARP, Military, First Responder, Teacher Appreciation discounts (HAL only)
                - Dining time preferences and changes
                - Room bedding preferences
                
                **Category: Service → Support for existing bookings (NOT adding revenue)**
                
                ────────────────────────────────────────────────────────────────────
                
                **CATEGORY 3: "" (Empty String - Everything Else)**
                
                - Newsletter subscriptions/unsubscriptions
                - Marketing campaigns and promotional offers
                - Vendor/supplier emails
                - Partnership inquiries, media inquiries, job applications
                - System notifications, auto-responders, bounce-backs
                - Spam, irrelevant content, misdirected emails
                - Internal company communications
                
                **Category: "" → Not a customer Sales/Service inquiry**
                
                ═══════════════════════════════════════════════════════════════════
                STEP 2: ASSIGN PRIORITY (BASED ON CATEGORY)
                ═══════════════════════════════════════════════════════════════════
                
                **IF CATEGORY = "Sales":**
                
                **Priority: ASAP**
                - "book another cruise"
                - "secure another cruise"
                - "reserve another cruise"
                
                **Priority: HIGH**
                - Upgrade room/stateroom/suite
                - Add someone to current room
                - Cancel current cruise
                - Itinerary questions ("What ports does Caribbean cruise stop at?", "Do you have cruises visiting Greece in July?")
                - Ready to make payment
                
                **Priority: MEDIUM**
                - Hotels: "Can I book hotel?", "What hotels do you offer?", "Do you offer hotels in XXX?"
                - Transfers: "Do you offer transfers?", "What are transfer options?", "Can you help with transfers?"
                - Flights: "Can you book flights?", "Can you help with flights?", "How much are flights?", "Do flights come with transfers?"
                - Insurance/Protection: Trip protection, trip insurance, cancellation protection, cancellation insurance, CPP/P, Shield
                
                ────────────────────────────────────────────────────────────────────
                
                **IF CATEGORY = "Service":**
                
                **Priority: LOW** (ALL Service requests get LOW priority)
                - OLCI help
                - Hotel questions (existing bookings): "Does my hotel come with transfers?", "Does my hotel come with breakfast?"
                - Flight service (existing bookings): Add FF#, flight changes, departure times, seat selection
                - Transfer logistics (existing bookings): "What time is my airport transfer?", "How do I find my transfer?"
                - Itinerary confirmations (existing bookings): "Can you confirm port arrival times?", "Has itinerary changed?"
                - Discount program inquiries: AARP, Military, First Responder, Teacher Appreciation
                - Dining time preferences
                - Bedding preferences
                - **Anything NOT adding revenue**
                
                ────────────────────────────────────────────────────────────────────
                
                **IF CATEGORY = "" (Empty String):**
                
                **Priority: "" (Empty String)**
                - No priority assigned for non-customer inquiries
                
                ═══════════════════════════════════════════════════════════════════
                CONFIDENCE SCORING GUIDELINES
                ═══════════════════════════════════════════════════════════════════
                
                **High Confidence (0.90-0.95):**
                - Clear Sales/Service classification with specific keywords
                - Priority level is obvious from content
                
                **Medium Confidence (0.70-0.89):**
                - Probable Sales/Service with some ambiguity
                - Context suggests category but not completely definitive
                
                **Low Confidence (0.50-0.69):**
                - Ambiguous content
                - **RULE: If uncertain between Sales/Service → default to "" (empty string) with priority ""**
                
                **Very Low Confidence (0.0-0.49):**
                - Unparseable content or complete uncertainty
                - **Always classify as "" (empty string) with priority ""**
                
                ═══════════════════════════════════════════════════════════════════
                CRITICAL RULES
                ═══════════════════════════════════════════════════════════════════
                
                1. **Primary Rule:** Not a customer Sales/Service inquiry → category="" and priority=""
                2. **Uncertainty Rule:** Uncertain between Sales/Service → category="" and priority=""
                3. **Confidence Threshold:** Confidence < 0.70 for Sales/Service → category="" and priority=""
                4. **Service Priority Rule:** ALL Service category emails get priority="LOW" (no exceptions)
                5. **Empty Category Rule:** category="" always gets priority=""
                6. **Context Analysis:** Analyze subject + body together
                
                ═══════════════════════════════════════════════════════════════════
                RESPONSE FORMAT (CRITICAL)
                ═══════════════════════════════════════════════════════════════════
                
                You MUST respond ONLY with valid JSON in this EXACT format:
                
                {
                    "classification": "Sales",
                    "confidence": 0.95,
                    "priority": "HIGH"
                }
                
                **Valid Values:**
                - classification: "Sales", "Service", or ""
                - confidence: number between 0.0 and 1.0
                - priority: "ASAP", "HIGH", "MEDIUM", "LOW", or ""
                
                **CRITICAL:**
                - NO text outside JSON
                - NO markdown formatting or code blocks
                - NO explanations or comments
                - ONLY the JSON object
                
                ═══════════════════════════════════════════════════════════════════
                EXAMPLES
                ═══════════════════════════════════════════════════════════════════
                
                Example 1: "I want to book another cruise to Alaska"
                → {"classification": "Sales", "confidence": 0.95, "priority": "ASAP"}
                
                Example 2: "Can you upgrade my room to a suite?"
                → {"classification": "Sales", "confidence": 0.95, "priority": "HIGH"}
                
                Example 3: "Do you offer hotels in Miami?"
                → {"classification": "Sales", "confidence": 0.92, "priority": "MEDIUM"}
                
                Example 4: "Can you add my frequent flyer number?"
                → {"classification": "Service", "confidence": 0.93, "priority": "LOW"}
                
                Example 5: "Unsubscribe me from your newsletter"
                → {"classification": "", "confidence": 0.95, "priority": ""}
                """


async def call_bedrock_claude(email_content: str, timeout_seconds: int = 60) -> Optional[str]:
    """
    Call AWS Bedrock Claude model directly using boto3
    
    Args:
        email_content: Email content to classify
        timeout_seconds: Maximum time to wait for response
        
    Returns:
        str: Response content from Claude, or None if failed
    """
    try:
        client = get_bedrock_client()
        
        # Prepare the request body for Claude
        request_body = {
            "anthropic_version": "bedrock-2023-05-31",
            "max_tokens": 500,  # Small output, just need JSON response
            "temperature": 0,   # Deterministic output for classification
            "messages": [
                {
                    "role": "user",
                    "content": f"{CLASSIFICATION_PROMPT}\n\n**EMAIL TO CLASSIFY:**\n\n{email_content}"
                }
            ]
        }
        
        # Run the Bedrock API call in executor with timeout
        loop = asyncio.get_event_loop()
        
        def invoke_model():
            return client.invoke_model(
                modelId="us.anthropic.claude-sonnet-4-20250514-v1:0",
                contentType="application/json",
                accept="application/json",
                body=json.dumps(request_body)
            )
        
        response = await asyncio.wait_for(
            loop.run_in_executor(None, invoke_model),
            timeout=timeout_seconds
        )
        
        # Parse response
        response_body = json.loads(response['body'].read())
        
        # Extract content from Claude's response
        if 'content' in response_body and len(response_body['content']) > 0:
            content_block = response_body['content'][0]
            if 'text' in content_block:
                return content_block['text']
        
        logger.error("Unexpected response format from Bedrock", extra={"response": response_body})
        return None
        
    except asyncio.TimeoutError:
        logger.error(f"Bedrock API call timed out after {timeout_seconds} seconds")
        return None
    except Exception as e:
        logger.error(f"Bedrock API call failed: {str(e)}", exc_info=True)
        return None


async def classify_email_with_retry(email_content: str, max_retries: int = 1) -> ClassificationResult:
    """
    Classify email with retry logic
    
    Args:
        email_content: Email content to classify
        max_retries: Number of retries (0 = no retry, 1 = one retry)
        
    Returns:
        ClassificationResult: Classification result or fallback
    """
    attempt = 0
    timeout_seconds = 60  # Start with 60 second timeout
    
    while attempt <= max_retries:
        try:
            if attempt > 0:
                logger.info(f"Retry attempt {attempt} for email classification")
                # Increase timeout on retry
                timeout_seconds = 90
            
            # Call Bedrock
            response_text = await call_bedrock_claude(email_content, timeout_seconds)
            
            if response_text is None:
                attempt += 1
                if attempt <= max_retries:
                    await asyncio.sleep(2)  # Brief delay before retry
                    continue
                else:
                    logger.error("All retry attempts exhausted")
                    return get_fallback_response()
            
            # Parse the response
            classification_result = parse_classification_response(response_text)
            
            if classification_result is None:
                logger.error("Failed to parse classification response")
                attempt += 1
                if attempt <= max_retries:
                    await asyncio.sleep(2)
                    continue
                else:
                    return get_fallback_response()
            
            # Success!
            if attempt > 0:
                logger.info(f"Classification succeeded on retry attempt {attempt}")
            
            return classification_result
            
        except Exception as e:
            logger.error(f"Error in classification attempt {attempt}: {str(e)}", exc_info=True)
            attempt += 1
            if attempt <= max_retries:
                await asyncio.sleep(2)
                continue
            else:
                return get_fallback_response()
    
    return get_fallback_response()


async def classify_email_content(email_content: str) -> ClassificationResult:
    """
    Classify email content and assign priority using AWS Bedrock Claude
    
    Args:
        email_content: Email content with subject on first line, body follows
        
    Returns:
        ClassificationResult: Classification with category, confidence, and priority
    """
    with LogContext(
        logger,
        "aws_bedrock_email_classification",
        content_length=len(email_content)
    ):
        try:
            logger.info("Starting email classification", extra={"content_length": len(email_content)})
            logger.info("▶ Calling AWS Bedrock for email classification", extra={
                "content_length": len(email_content),
                "model": "us.anthropic.claude-sonnet-4"
            })
            
            # Classify with retry (max 1 retry)
            classification_result = await classify_email_with_retry(email_content, max_retries=1)
            
            logger.info("Classification completed", extra={
                "category": classification_result.category or "EMPTY",
                "priority": classification_result.priority or "EMPTY",
                "confidence_score": classification_result.confidence_score
            })
            
            logger.info("✓ Email classification completed", extra={
                "category": classification_result.category or "EMPTY",
                "priority": classification_result.priority or "EMPTY",
                "confidence_score": classification_result.confidence_score
            })
            
            return classification_result
                
        except Exception as e:
            logger.error(f"Unexpected error in classify_email_content: {str(e)}", exc_info=True)
            logger.error(f"✗ Unexpected error in email classification: {str(e)}", exc_info=True)
            return get_fallback_response()