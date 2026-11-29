import re

# Use centralized logger for Azure Application Insights
from helpers.logger import get_logger

logger = get_logger("extraction")


def extract_brn(input_text):

    """
    Extracts valid 6-character alphanumeric strings from the input text,
    excluding those that are purely numeric or alphabetic.
    
    Args:
        input_text (str): The text from which to extract strings.
        
    Returns:
        list: A list of valid 6-character alphanumeric strings.
    """
    
    # Define the regex pattern to extract 6-character alphanumeric strings
    # alphanumeric_pattern = r'\b[A-Za-z0-9]{6}\b'
    
    # # Find all 6-character alphanumeric strings in the input text
    # all_matches = re.findall(alphanumeric_pattern, input_text)
    
    # # Define a regex pattern to find 6-character strings consisting of only letters
    # alphabetic_pattern = r'\b[A-Za-z]{6}\b'
    # alphabetic_matches = re.findall(alphabetic_pattern, ",".join(all_matches))
    
    # # Define a regex pattern to find 6-character strings consisting of only digits
    # numeric_pattern = r'\b[0-9]{6}\b'
    # numeric_matches = re.findall(numeric_pattern, ",".join(all_matches))
    
    # # Use set difference to filter out purely alphabetic and numeric matches from all matches
    # filtered_set = set(all_matches) - (set(alphabetic_matches) | set(numeric_matches))
    
    # # Convert the filtered set back to a list
    # filtered_list = list(filtered_set)
    # logger.info(f"Total matches for BRN: {len(filtered_list)}")
    
    # return filtered_list
    valid_pattern = r'\b[A-Z0-9]{6}\b'   # Matches 6-character alphanumeric strings (uppercase only)
    numeric_pattern = r'\b[0-9]{6}\b'    # Matches 6-digit numeric strings (to exclude)

    # Find all potential BRNs
    all_matches = re.findall(valid_pattern, input_text)

    # Exclude purely numeric matches
    filtered_matches = [match for match in all_matches if not re.fullmatch(numeric_pattern, match)]

    logger.info(f"Extracted {len(filtered_matches)} valid BRNs: {filtered_matches}")

    return filtered_matches
