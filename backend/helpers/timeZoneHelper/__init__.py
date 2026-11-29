"""
Timezone Helper Module
Converts ANY global timezone to PST (Pacific Standard Time) only
Supports multiple date-time formats dynamically
"""

import re
from typing import Optional, Dict, Any, List, Tuple
from datetime import datetime
from zoneinfo import ZoneInfo, available_timezones

from helpers.logger import get_logger, LogContext

logger = get_logger("timeZoneHelper")


def infer_timezone_from_abbreviation(timezone_str: str) -> Optional[str]:
    """
    Infer IANA timezone from common timezone abbreviations and names.
    This function maps user-friendly timezone names to IANA identifiers.
    Supports compound timezone names (e.g., "Pacific Time - US & Canada").
    
    Args:
        timezone_str: User-provided timezone string (e.g., "CST", "Central Time", "America/Chicago")
        
    Returns:
        IANA timezone identifier or None if not found
    """
    timezone_str = timezone_str.strip()
    
    # Common timezone abbreviation and name mappings
    timezone_mappings = {
        # Common US Timezones
        "EST": "America/New_York",
        "EDT": "America/New_York",
        "CST": "America/Chicago",
        "CDT": "America/Chicago",
        "MST": "America/Denver",
        "MDT": "America/Denver",
        "PST": "America/Los_Angeles",
        "PDT": "America/Los_Angeles",
        "AKST": "America/Anchorage",
        "AKDT": "America/Anchorage",
        "HST": "Pacific/Honolulu",
        "HDT": "Pacific/Honolulu",
        
        # Common US Timezone Phrases
        "Eastern": "America/New_York",
        "Eastern Time": "America/New_York",
        "ET": "America/New_York",
        "Central": "America/Chicago",
        "Central Time": "America/Chicago",
        "CT": "America/Chicago",
        "Mountain": "America/Denver",
        "Mountain Time": "America/Denver",
        "MT": "America/Denver",
        "Pacific": "America/Los_Angeles",
        "Pacific Time": "America/Los_Angeles",
        "PT": "America/Los_Angeles",
        "Alaska": "America/Anchorage",
        "Alaska Time": "America/Anchorage",
        "Hawaii": "Pacific/Honolulu",
        "Hawaiian Time": "Pacific/Honolulu",
        
        # US & Canada variants (common in scheduling apps)
        "Pacific Time - US & Canada": "America/Los_Angeles",
        "Pacific Time (US & Canada)": "America/Los_Angeles",
        "Mountain Time - US & Canada": "America/Denver",
        "Mountain Time (US & Canada)": "America/Denver",
        "Central Time - US & Canada": "America/Chicago",
        "Central Time (US & Canada)": "America/Chicago",
        "Eastern Time - US & Canada": "America/New_York",
        "Eastern Time (US & Canada)": "America/New_York",
        
        # Arizona (does not observe DST, uses MST year-round)
        "Arizona": "America/Phoenix",
        "Arizona Time": "America/Phoenix",
        "Arizona, Yukon Time": "America/Phoenix",  # Arizona portion
        
        # UTC variants
        "UTC": "UTC",
        "GMT": "UTC",
        
        # European Timezones
        "BST": "Europe/London",
        "CET": "Europe/Paris",
        "CEST": "Europe/Paris",
        
        # Asian Timezones
        "IST": "Asia/Kolkata",
        "India Standard Time": "Asia/Kolkata",
        "JST": "Asia/Tokyo",
        "Japan Standard Time": "Asia/Tokyo",
        "China Standard Time": "Asia/Shanghai",
        
        # Australian Timezones
        "AEST": "Australia/Sydney",
        "AEDT": "Australia/Sydney",
        "Australian Eastern Standard Time": "Australia/Sydney",
    }
    
    # First pass: exact match (case-insensitive)
    for key, value in timezone_mappings.items():
        if timezone_str.lower() == key.lower():
            logger.debug(f"Timezone exact match: {timezone_str} → {value}")
            return value
    
    # Second pass: check if the input contains any of the known timezone names
    # Prioritize longer matches for compound names
    sorted_keys = sorted(timezone_mappings.keys(), key=len, reverse=True)
    for key in sorted_keys:
        if key.lower() in timezone_str.lower():
            logger.debug(f"Timezone partial match: {timezone_str} → {timezone_mappings[key]}")
            return timezone_mappings[key]
    
    # Third pass: try to use it directly as IANA timezone identifier
    try:
        if timezone_str in available_timezones():
            logger.debug(f"Timezone is valid IANA identifier: {timezone_str}")
            return timezone_str
    except Exception:
        pass
    
    # Last resort: try to find partial matches in IANA timezones
    timezone_str_lower = timezone_str.lower()
    for iana_tz in available_timezones():
        iana_tz_lower = iana_tz.lower()
        if timezone_str_lower in iana_tz_lower or iana_tz_lower in timezone_str_lower:
            logger.debug(f"Timezone fuzzy match: {timezone_str} → {iana_tz}")
            return iana_tz
    
    logger.warning(f"⚠ Could not infer timezone for: {timezone_str}")
    return None


def _parse_datetime_flexible(datetime_str: str) -> Tuple[Optional[datetime], Optional[str]]:
    """
    Flexibly parse datetime strings in various formats.
    
    Supported formats:
    - "Monday, October 28, 2025 10:00am"
    - "Monday, 28 October 2025 10:00am"
    - "Friday, 19 December 2025 07:30am"
    - "December 3, 2025 08:00am"
    - "3 December 2025 08:00am"
    - And more variations...
    
    Args:
        datetime_str: Combined date and time string to parse
        
    Returns:
        Tuple of (parsed datetime object or None, error message or None)
    """
    # List of datetime format patterns to try, in order of preference
    format_patterns = [
        # Full weekday with month name first, then numeric day
        "%A, %B %d, %Y %I:%M%p",          # "Monday, October 28, 2025 10:00am"
        "%A, %B %d %Y %I:%M%p",            # "Monday, October 28 2025 10:00am" (no comma after day)
        
        # Full weekday with numeric day first, then month name
        "%A, %d %B, %Y %I:%M%p",          # "Monday, 28 October, 2025 10:00am"
        "%A, %d %B %Y %I:%M%p",            # "Monday, 28 October 2025 10:00am"
        
        # Without weekday, month name first
        "%B %d, %Y %I:%M%p",               # "October 28, 2025 10:00am"
        "%B %d %Y %I:%M%p",                # "October 28 2025 10:00am"
        
        # Without weekday, numeric day first
        "%d %B, %Y %I:%M%p",               # "28 October, 2025 10:00am"
        "%d %B %Y %I:%M%p",                # "28 October 2025 10:00am"
        
        # Abbreviated weekday variants
        "%a, %B %d, %Y %I:%M%p",          # "Mon, October 28, 2025 10:00am"
        "%a, %d %B, %Y %I:%M%p",          # "Mon, 28 October, 2025 10:00am"
        
        # Numeric date formats
        "%m/%d/%Y %I:%M%p",                # "10/28/2025 10:00am"
        "%d/%m/%Y %I:%M%p",                # "28/10/2025 10:00am"
        "%Y-%m-%d %I:%M%p",                # "2025-10-28 10:00am"
    ]
    
    # Try each format pattern
    for fmt in format_patterns:
        try:
            dt = datetime.strptime(datetime_str, fmt)
            logger.debug(f"Successfully parsed datetime with format: {fmt}")
            return dt, None
        except ValueError:
            continue
    
    # If all formats fail, return error
    error_msg = f"Could not parse datetime: '{datetime_str}'. Tried {len(format_patterns)} different formats."
    return None, error_msg


def _extract_components_flexible(datetime_str: str) -> Optional[Tuple[str, str, str]]:
    """
    Extract time, date, and timezone components from input string using flexible regex patterns.
    
    Supports various orderings and formats:
    - "10:00am - Monday, October 28, 2025 (Central Time)"
    - "08:30am - Monday, 8 December 2025 (Pacific Time - US & Canada)"
    - "07:30am - Friday, 19 December 2025 (Pacific Time - US & Canada)"
    
    Args:
        datetime_str: Full datetime string with timezone
        
    Returns:
        Tuple of (time_str, date_str, timezone_str) or None if parsing fails
    """
    # Pattern 1: Time - Date (Timezone)
    # Matches: "10:00am - Monday, October 28, 2025 (Central Time)"
    pattern1 = r'(\d{1,2}:\d{2}(?:am|pm))\s*-\s*([^(]+)\s*\(([^)]+)\)'
    
    match = re.match(pattern1, datetime_str.strip(), re.IGNORECASE)
    if match:
        time_str = match.group(1).strip()
        date_str = match.group(2).strip()
        timezone_str = match.group(3).strip()
        
        logger.debug(f"Extracted components - Time: {time_str}, Date: {date_str}, TZ: {timezone_str}")
        return time_str, date_str, timezone_str
    
    return None


def convert_timezone_to_pst(datetime_str: str) -> Dict[str, Any]:
    """
    Convert datetime string with ANY timezone to PST (Pacific Standard Time).
    Target timezone is ALWAYS America/Los_Angeles (PST/PDT).
    
    NOW SUPPORTS DYNAMIC DATE FORMATS:
    - "10:00am - Monday, October 28, 2025 (Central Time)"
    - "08:30am - Monday, 8 December 2025 (Pacific Time - US & Canada)"
    - "07:30am - Friday, 19 December 2025 (Arizona, Yukon Time)"
    
    Args:
        datetime_str: Datetime string with flexible format
        
    Returns:
        Dictionary containing conversion details with PST as target
        
    Raises:
        ValueError: If input format is invalid or timezone cannot be recognized
        Exception: For other conversion errors
    """
    # FIXED TARGET TIMEZONE - ALWAYS PST
    TARGET_TIMEZONE = "America/Los_Angeles"
    
    with LogContext(logger, "timezone_conversion_to_pst", input_string=datetime_str[:50]):
        # Extract components flexibly
        components = _extract_components_flexible(datetime_str)
        
        if not components:
            logger.error(f"✗ Invalid datetime format", extra={"input": datetime_str[:100]})
            raise ValueError(
                "Invalid format. Expected format like: '10:00am - Monday, October 10, 2025 (Central Time)' "
                "or '08:30am - Friday, 19 December 2025 (Pacific Time - US & Canada)'"
            )

        time_str, date_str, timezone_input = components

        logger.info(f"Parsing timezone conversion", extra={
            "time": time_str,
            "date": date_str,
            "source_tz_input": timezone_input
        })

        # Combine date and time for flexible parsing
        datetime_combined = f"{date_str} {time_str}"
        
        # Try flexible datetime parsing
        dt_naive, parse_error = _parse_datetime_flexible(datetime_combined)
        
        if dt_naive is None:
            logger.error(f"✗ Failed to parse datetime: {parse_error}", extra={"datetime_string": datetime_combined})
            raise ValueError(f"Invalid date/time format: {parse_error}")

        # Infer source timezone from user input
        source_tz_name = infer_timezone_from_abbreviation(timezone_input)
        if not source_tz_name:
            logger.error(f"✗ Timezone inference failed", extra={"timezone_input": timezone_input})
            raise ValueError(
                f"Could not recognize timezone: '{timezone_input}'. "
                "Try using IANA timezone names (e.g., 'America/Chicago', 'Asia/Kolkata') "
                "or common abbreviations (e.g., 'CST', 'IST', 'EST')"
            )

        logger.info(f"Source timezone inferred", extra={
            "input_tz": timezone_input,
            "iana_tz": source_tz_name
        })

        # Convert to PST (target timezone is ALWAYS America/Los_Angeles)
        try:
            source_tz = ZoneInfo(source_tz_name)
            target_tz = ZoneInfo(TARGET_TIMEZONE)
            
            dt_with_tz = dt_naive.replace(tzinfo=source_tz)
            converted_time = dt_with_tz.astimezone(target_tz)
        except Exception as tz_error:
            logger.error(f"✗ Timezone conversion failed", extra={
                "source_tz": source_tz_name,
                "target_tz": TARGET_TIMEZONE,
                "error": str(tz_error)
            }, exc_info=True)
            raise Exception(f"Timezone conversion error: {str(tz_error)}")

        # Format output
        output_format = converted_time.strftime("%m/%d/%Y %H:%M:%S")
        
        result = {
            "original_datetime": datetime_str,
            "original_timezone_input": timezone_input,
            "source_timezone_iana": source_tz_name,
            "converted_datetime_pst": output_format,
            "pst_timezone_abbr": converted_time.strftime("%Z"),  # Will be PST or PDT
            "utc_offset": converted_time.strftime("%z")
        }
        
        logger.info(f"✓ Timezone conversion successful", extra={
            "source_tz": f"{timezone_input} ({source_tz_name})",
            "converted_pst": f"{output_format} {result['pst_timezone_abbr']}",
            "utc_offset": result['utc_offset']
        })
        
        return result


def validate_datetime_format(datetime_str: str) -> bool:
    """
    Validate if datetime string matches expected format (now more permissive).
    
    Args:
        datetime_str: String to validate
        
    Returns:
        True if format is valid, False otherwise
    """
    # More permissive pattern - just check for basic structure
    components = _extract_components_flexible(datetime_str)
    is_valid = components is not None
    
    logger.debug(f"Datetime format validation", extra={
        "input": datetime_str[:100],
        "is_valid": is_valid
    })
    
    return is_valid
