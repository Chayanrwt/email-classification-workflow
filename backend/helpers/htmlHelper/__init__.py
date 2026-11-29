from bs4 import BeautifulSoup
from bs4.element import NavigableString, Tag
import re

from helpers.logger import get_logger, LogContext

logger = get_logger("htmlHelper")

def extract_para_message(html_content):
    with LogContext(logger, "extract_html_content", content_length=len(html_content) if html_content else 0):
        try:
            # Parse the HTML content using BeautifulSoup
            soup = BeautifulSoup(html_content, features="lxml")

            # Remove the warning about external mail
            warning_divs = soup.find_all('div', style=lambda value: value and 'background-color:yellow' in value)
            for div in warning_divs:
                div.decompose()

            # Extract the main email content
            body = soup.find('body')
            if body:
                # Extract and return only the text content within the body
                full_message = body.get_text(strip=True, separator='\n')
            else:
                full_message = ""
            
            logger.info(f"✓ HTML content extracted", extra={"extracted_length": len(full_message)})
            return full_message

        except Exception as e:
                logger.error(f"Error extracting HTML content: {str(e)}", exc_info=True)
                raise RuntimeError(f"Failed to process HTML data") from e

def mask_credit_card(email_body):
    # Match patterns that could be credit cards (groups of digits with separators)
    # This will match various formats like: 1234 5678 9012 3456, 1234-5678-9012-3456, etc.
    pattern = r'\b\d{4}[- ]?\d{4}[- ]?\d{4}[- ]?\d{3,4}\b'
    
    # Function to mask the found credit card number
    def mask_match(match):
        card_number = match.group(0)
        # Remove all non-digit characters to count actual digits
        digits_only = re.sub(r'\D', '', card_number)
        
        # Only mask if it's 15-19 digits (valid credit card length range)
        # This prevents masking 10-digit phone numbers like "250 801 4033"
        if 15 <= len(digits_only) <= 19:
            # Mask all but the last 4 digits
            masked_number = '**** **** **** ' + digits_only[-4:]
            return masked_number
        else:
            # Return original if not in credit card length range (like phone numbers)
            return card_number

    # Substitute the found credit card numbers with masked versions
    masked_email_body = re.sub(pattern, mask_match, email_body)
    return masked_email_body

def mask_sensitive_data(text):
    # Define patterns for specific countries and data types
    country_specific_patterns = {
        # Driver License Numbers
        "UK_DL": r"[A-Z]{5}\d{6}[A-Z]{2}",  # UK Driver License format
        "India_DL": r"[A-Z]{2}\d{2}\s?\d{11}",  # India Driver License format
        "USA_DL": r"[A-Za-z]{1}\d{3}-\d{4}-\d{4}\b",  # USA India Driver License format
        "CN_DL": r"\d{3}-\d{4}-\d{4}\b",  # CN Driver License format

        # Passport Numbers
        "UK_PASSPORT": r"[A-Z]{2}\d{7}",  # UK Passport format
        "India_PASSPORT": r"[A-Z]{1,2}\d{7}",  # India Passport format
        "US_PASSPORT": r"[A-Z]{2}\d{7}",  # US Passport format
        "Canada_PASSPORT": r"^[A-Z]{2}\d{8}[A-Z]$",  # Canada Passport format

        # Loan Account Details        
        "LOAN_ACCOUNT": r"\b\w{4}-\d{6}-\d{4}\b",  
        # Example Loan account pattern (e.g., LOAN-123456-7890)       
        # Medical Information (e.g., medical record number or ID)        
        "MEDICAL_ID": r"\b\w{3}-\d{6}\b",  
        # Financial Transaction Data        
        "TRANSACTION_ID": r"\bTXN-\d{10}\b",  # Transaction IDs (e.g., TXN-1234567890)
        # Credit Card Numbers (Visa, MasterCard, etc.)
        # "CREDIT_CARD": r"\b(?:\d{4}[- ]?){3}\d{4}\b",  # Basic Credit Card pattern

        # Social Security Numbers (SSN)
        "US_SSN": r"\b\d{3}-\d{2}-\d{4}\b",  # US SSN format
        "continuous_ssn_pattern": r'\b\d{9}\b'
    }

    # Pattern for mobile numbers (based on common formats, e.g., US, UK, India)
    mobile_number_patterns = [
        r"\b\d{10}\b",  # 10 digit mobile numbers (common in India, US)
        r"\b\d{3}[-\s]?\d{3}[-\s]?\d{4}\b",  # Mobile number format with dashes/spaces (e.g., US, UK)
        r"\b\+?\d{1,4}[-\s]?\(?\d{1,4}\)?[-\s]?\d{1,4}[-\s]?\d{1,4}\b"  # International formats
    ]

    # Fallback pattern for global matching (general for sensitive info)
    # global_pattern = r"\b([A-Z]{1,3})?\d{4,15}([A-Z]{1,3})?\b"
    global_pattern = r""

    def mask_match(match, prefix_len=2, suffix_len=2):
        """
        Mask all characters in the match except for the prefix and suffix.
        """
        value = match.group(0)
        return value[:prefix_len] + "*" * (len(value) - prefix_len - suffix_len) + value[-suffix_len:]

    # Function to check if the match is a mobile number
    def is_mobile_number(value):
        for pattern in mobile_number_patterns:
            if re.fullmatch(pattern, value):
                return True
        return False

    # Function to check if the match is a standalone number
    def is_standalone_number(value):
        return re.fullmatch(r"\b\d{10}\b", value) is not None

    masked_text = text

    # Apply country-specific patterns (masking sensitive data)
    for key, pattern in country_specific_patterns.items():
        masked_text = re.sub(
            pattern,
            lambda m: mask_match(m, prefix_len=2, suffix_len=2),
            masked_text
        )

    # Ensure mobile numbers are not masked
    def mask_without_mobile_numbers(match):
        value = match.group(0)
        # If the match is a mobile number, leave it unmasked
        if is_mobile_number(value):
            return value
        return mask_match(match, prefix_len=2, suffix_len=2)

    # Apply the masking, but skip mobile numbers
    masked_text = re.sub(global_pattern, mask_without_mobile_numbers, masked_text)

    return masked_text

def replace_multiple_newlines(text):
    # Replace multiple newlines with a single newline
    return re.sub(r'\n+', '\n', text)

def extract_text_preserve_format(html_content):
    # soup = BeautifulSoup(html_content, "html.parser")

    # Parse the HTML content
    soup = BeautifulSoup(html_content, "html.parser")
    
    # Extract text from the parsed HTML
    return soup.get_text(separator='\n', strip=True)


def extract_email_body(email: str) -> str:
    # Remove greetings
    greetings = ["Dear", "Hello", "Hi", "Greetings", "Hey"]
    logger.debug('Removing greetings from email body')
    # for greeting in greetings:
    #     email = re.sub(rf'^{greeting}.*?(\n|\r)', '', email, flags=re.MULTILINE | re.IGNORECASE)

    # Remove signature
    logger.debug('Removing signature from email body')
    # Define a regex pattern to identify the signature
    signature_pattern = re.compile(r'''
        (?:\n?--?\s*|\n?Best regards,\s*|\n?Sincerely,\s*|\n?Regards,\s*|\n?Thank you,\s*|\n?Thanks,\s*)  # Common signature indicators
        (.*?)(?:\n{2,}|\Z)  # Capture everything until double newline or end of string
    ''', re.IGNORECASE | re.DOTALL | re.VERBOSE)

    # Use sub to replace the signature with an empty string
    email = signature_pattern.sub('', email)
    
    # Define the regex pattern using 'External Email:' and 'Submit a Phish' button.
    pattern = r'External Email:.*?Submit a Phish button\.'

    # Remove the matched text from the email body
    email = re.sub(pattern, '', email, flags=re.DOTALL)
    
    # Trim and return the cleaned email body
    return email.strip()