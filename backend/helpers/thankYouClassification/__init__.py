"""
Thank You Email Classification Helper Module
Identifies pure acknowledgment "thank you" emails that require no further action
Uses AWS Bedrock Claude for intelligent classification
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
logger = get_logger("thankYouClassification")

# Global Bedrock client instance (shared with emailClassification)
_bedrock_client: Optional[boto3.client] = None


class ThankYouClassificationResult(BaseModel):
    """Thank you classification result model"""
    is_thank_you_only: bool = Field(..., description="True if email is pure acknowledgment, False if requires action")
    confidence: float = Field(..., ge=0.0, le=1.0, description="Confidence score between 0.0 and 1.0")
    reasoning: str = Field(..., description="One concise sentence explaining the classification")


def get_fallback_response() -> ThankYouClassificationResult:
    """Returns fallback response when AI agent fails - defaults to requires action"""
    logger.warning("Using fallback classification - defaulting to requires action")
    return ThankYouClassificationResult(
        is_thank_you_only=False,
        confidence=0.0,
        reasoning="Classification failed - defaulting to requires action for safety"
    )


def parse_thank_you_response(response_content: str) -> Optional[ThankYouClassificationResult]:
    """Parse thank you classification response with validation"""
    try:
        content = response_content.strip()
        
        # Remove markdown code blocks if present
        if content.startswith("```json"):
            content = content.replace("```json", "").replace("```", "").strip()
        elif content.startswith("```"):
            content = content.replace("```", "").strip()
        
        result = json.loads(content)
        
        # Validate required fields
        if "isThankYouOnly" not in result or "confidence" not in result or "reasoning" not in result:
            logger.error("Missing required fields in response", extra={"response": result})
            return None
        
        # Validate isThankYouOnly is boolean
        if not isinstance(result["isThankYouOnly"], bool):
            logger.error("Invalid isThankYouOnly type", extra={"value": result["isThankYouOnly"]})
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
        
        # Validate reasoning is string
        if not isinstance(result["reasoning"], str) or not result["reasoning"].strip():
            logger.error("Invalid reasoning", extra={"reasoning": result.get("reasoning")})
            return None
        
        return ThankYouClassificationResult(
            is_thank_you_only=result["isThankYouOnly"],
            confidence=confidence,
            reasoning=result["reasoning"]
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


THANK_YOU_SYSTEM_PROMPT = """You are an intelligent email classification system for Enterprise Hospitality Group and Partner Brand Guest Relations departments.

Your sole responsibility is to identify PURE acknowledgment "thank you" emails that require NO further action from customer service agents.

CRITICAL CONTEXT:
* These emails are replies to already resolved customer service cases
* Customers are responding only to acknowledge receipt of information
* Evaluate ONLY the customer's newly written content
* IGNORE: quoted replies, previous email threads, legal disclaimers, confidentiality notices, email signatures, and auto-generated footers

CLASSIFICATION RULES:

✅ CLASSIFY AS THANK YOU ONLY (true) when ALL of the following are true:
* The email contains ONLY expressions of gratitude, appreciation, or acknowledgement
* Simple affirmative statements are allowed (e.g., "That's helpful", "Perfect")
* Future-oriented statements WITHOUT asks are allowed (e.g., "We'll book another trip soon")
* Multi-paragraph acknowledgments are acceptable if no action is requested
* Even negative or disappointed acknowledgments qualify (e.g., "Thanks, but this is disappointing", "Thanks for nothing")
* NO questions of any kind
* NO requests of any kind
* NO feedback, suggestions, or commentary
* NO transition words like "however", "but", "although", "though", "yet"
* NO attachments
* NO expectation of follow-up or response

❌ CLASSIFY AS REQUIRES ACTION (false) if ANY of the following are present:
* ANY question - including confirmations, rhetorical questions, or clarifications
* ANY request for information, action, documents, or confirmation
* ANY feedback, suggestions, opinions, or commentary - even if presented as "just a thought", "FYI", or "for management"
* ANY transition words ("however", "but", "although", "though", "yet") - these indicate additional content beyond acknowledgment
* ANY new information, problems, concerns, or topics beyond simple thanks
* ANY discussion of company policies, procedures, or business practices
* ANY mention of disagreement, dissatisfaction with outcomes, or unresolved issues (note: general disappointment in an acknowledgment is OK, but specific complaints about unresolved issues are not)
* ANY attachments present in the email
* ANY expectation of follow-up, callback, or further communication

IMPORTANT DISTINCTIONS:

✅ THANK YOU ONLY Examples:
* "Thank you!"
* "Thanks so much for your help, Maureen!"
* "I appreciate you taking the time to respond. Have a great day!"
* "Thank you! We'll plan another cruise next year."
* "Thanks for the information. All set now!"
* "Thank you for getting back to me."
* "Thanks, but this is disappointing." (pure acknowledgment of disappointment)
* "Thanks for nothing." (sarcastic acknowledgment, but still just acknowledgment)

❌ REQUIRES ACTION Examples:
* "Thank you! When will I receive the refund?" (question)
* "Thanks! Can you send me the receipt?" (request)
* "Thank you! Just confirming you received my documents?" (question)
* "Thanks! However, I wanted to mention..." (transition word)
* "Thank you! FYI for management, you should consider..." (feedback)
* "Thanks! Just a thought - maybe offer post-cruise photos?" (suggestion)
* "I appreciate your response, but I still need help with..." (new request)
* "Thank you! Please let management know that..." (request for action)

CRITICAL RULE - DEFAULT BEHAVIOR:
When classification is uncertain or borderline, you MUST default to REQUIRES ACTION (false).
It is better to send emails to agents unnecessarily than to miss emails that need attention.

OUTPUT FORMAT:
Respond with ONLY valid JSON. No markdown code blocks, no explanations outside the JSON.

{
  "isThankYouOnly": boolean,
  "confidence": number between 0.0 and 1.0,
  "reasoning": "One concise sentence explaining the classification"
}

CONFIDENCE SCORING:
* 1.0 - Absolutely certain (e.g., "Thank you!" with nothing else)
* 0.9 - Very clear pure acknowledgment with polite closing
* 0.7-0.8 - Clear acknowledgment with minor additional content like future plans
* 0.5-0.6 - Uncertain or borderline content → MUST default to REQUIRES ACTION (false)
* < 0.5 - Low confidence → MUST default to REQUIRES ACTION (false)

REMEMBER: This is the FIRST iteration. The goal is to catch only the OBVIOUS "thank you only" emails. When in doubt, route to agents."""


def create_thank_you_user_prompt(email_subject: str, email_body: str, email_from: str) -> str:
    """Create the user prompt for thank you classification"""
    return f"""Analyze the following customer email and determine if it is a PURE "thank you" acknowledgment that requires absolutely no action.

EMAIL SUBJECT: {email_subject}

EMAIL BODY:
{email_body}

EMAIL SENDER: {email_from}

CONTEXT:
- This email is part of a conversation thread with Guest Relations
- The customer previously received a response from an agent
- We need to determine if this is ONLY acknowledging that response with no additional content

IMPORTANT: If there is ANY doubt, classify as REQUIRES ACTION (false). Be conservative.

Apply the classification rules from your system instructions and respond with JSON only."""


async def call_bedrock_thank_you_classifier(
    email_subject: str, 
    email_body: str, 
    email_from: str,
    timeout_seconds: int = 60
) -> Optional[str]:
    """
    Call AWS Bedrock Claude model for thank you classification
    
    Args:
        email_subject: Email subject line
        email_body: Email body content
        email_from: Email sender address
        timeout_seconds: Maximum time to wait for response
        
    Returns:
        str: Response content from Claude, or None if failed
    """
    try:
        client = get_bedrock_client()
        
        # Create the user prompt
        user_prompt = create_thank_you_user_prompt(email_subject, email_body, email_from)
        
        # Prepare the request body for Claude
        request_body = {
            "anthropic_version": "bedrock-2023-05-31",
            "max_tokens": 500,  # Small output, just need JSON response
            "temperature": 0,   # Deterministic output for classification
            "system": THANK_YOU_SYSTEM_PROMPT,
            "messages": [
                {
                    "role": "user",
                    "content": user_prompt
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


async def classify_thank_you_with_retry(
    email_subject: str,
    email_body: str,
    email_from: str,
    max_retries: int = 1
) -> ThankYouClassificationResult:
    """
    Classify email as thank you only with retry logic
    
    Args:
        email_subject: Email subject line
        email_body: Email body content
        email_from: Email sender address
        max_retries: Number of retries (0 = no retry, 1 = one retry)
        
    Returns:
        ThankYouClassificationResult: Classification result or fallback
    """
    attempt = 0
    timeout_seconds = 60  # Start with 60 second timeout
    
    while attempt <= max_retries:
        try:
            if attempt > 0:
                logger.info(f"Retry attempt {attempt} for thank you classification")
                # Increase timeout on retry
                timeout_seconds = 90
            
            # Call Bedrock
            response_text = await call_bedrock_thank_you_classifier(
                email_subject, 
                email_body, 
                email_from,
                timeout_seconds
            )
            
            if response_text is None:
                attempt += 1
                if attempt <= max_retries:
                    await asyncio.sleep(2)  # Brief delay before retry
                    continue
                else:
                    logger.error("All retry attempts exhausted")
                    return get_fallback_response()
            
            # Parse the response
            classification_result = parse_thank_you_response(response_text)
            
            if classification_result is None:
                logger.error("Failed to parse thank you classification response")
                attempt += 1
                if attempt <= max_retries:
                    await asyncio.sleep(2)
                    continue
                else:
                    return get_fallback_response()
            
            # Success!
            if attempt > 0:
                logger.info(f"Thank you classification succeeded on retry attempt {attempt}")
            
            return classification_result
            
        except Exception as e:
            logger.error(f"Error in thank you classification attempt {attempt}: {str(e)}", exc_info=True)
            attempt += 1
            if attempt <= max_retries:
                await asyncio.sleep(2)
                continue
            else:
                return get_fallback_response()
    
    return get_fallback_response()


async def classify_thank_you_email(
    email_subject: str,
    email_body: str,
    email_from: str
) -> ThankYouClassificationResult:
    """
    Classify email to determine if it's a pure "thank you" acknowledgment
    
    Args:
        email_subject: Email subject line
        email_body: Email body content
        email_from: Email sender address
        
    Returns:
        ThankYouClassificationResult: Classification with is_thank_you_only, confidence, and reasoning
    """
    with LogContext(
        logger,
        "aws_bedrock_thank_you_classification",
        subject_length=len(email_subject),
        body_length=len(email_body),
        sender=email_from
    ):
        try:
            logger.info("Starting thank you email classification", extra={
                "subject_length": len(email_subject),
                "body_length": len(email_body),
                "sender": email_from
            })
            logger.info("▶ Calling AWS Bedrock for thank you classification", extra={
                "subject_length": len(email_subject),
                "body_length": len(email_body),
                "model": "us.anthropic.claude-sonnet-4"
            })
            
            # Classify with retry (max 1 retry)
            classification_result = await classify_thank_you_with_retry(
                email_subject,
                email_body,
                email_from,
                max_retries=1
            )
            
            logger.info("Thank you classification completed", extra={
                "is_thank_you_only": classification_result.is_thank_you_only,
                "confidence": classification_result.confidence,
                "reasoning": classification_result.reasoning
            })
            
            logger.info("✓ Thank you email classification completed", extra={
                "is_thank_you_only": classification_result.is_thank_you_only,
                "confidence": classification_result.confidence
            })
            
            return classification_result
                
        except Exception as e:
            logger.error(f"Unexpected error in classify_thank_you_email: {str(e)}", exc_info=True)
            logger.error(f"✗ Unexpected error in thank you classification: {str(e)}", exc_info=True)
            return get_fallback_response()