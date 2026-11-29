import smbclient
import base64
import email
from email import policy
from email.parser import BytesParser
import socket
import time

# Use centralized logger for Azure Application Insights
from helpers.logger import get_logger

logger = get_logger("smb")

# ============================================================================
# SMB Resilience Configuration
# ============================================================================
# These values control the retry-and-reset behavior that prevents stale
# connections from causing silent upload failures (the root cause of
# missing Enterprise CRM attachments).
#
# MAX_RETRIES:   Total number of attempts per SMB operation.
# RETRY_DELAYS:  Seconds to wait before each attempt (index 0 = first attempt).
# SMB_TIMEOUT:   Socket-level timeout to prevent indefinite hangs on dead
#                connections.
#
# IMPORTANT: We use per-operation connection caches (not the global cache)
# to prevent concurrent requests from killing each other's connections.
# ============================================================================
MAX_RETRIES = 3
RETRY_DELAYS = [0, 2, 5]  # seconds: immediate, 2s, 5s
SMB_TIMEOUT = 30  # seconds

# Retryable error phrases from smbprotocol exceptions that don't map to
# standard Python exception types (TimeoutError, ConnectionError, etc.)
#
# IMPORTANT: These phrases are matched case-insensitively against str(exception).
# Categories:
#   - Connection-level errors (socket closed, broken pipe, etc.)
#   - SMB server-side NTSTATUS errors (STATUS_NO_MEMORY, etc.)
#     These appear as "Received unexpected status from the server: ..."
#     and represent transient server resource issues that resolve on retry.
_RETRYABLE_ERROR_PHRASES = [
    # --- Connection-level errors ---
    "socket was closed",
    "connection reset",
    "broken pipe",
    "connection refused",
    "timed out",
    "connection aborted",
    "network name is no longer available",
    "the transport connection",
    "an existing connection was forcibly closed",
    "session is disconnected",
    "no longer available",
    # --- SMB server-side NTSTATUS errors (transient) ---
    # Catches ALL server-side errors like STATUS_NO_MEMORY (0xc0000017),
    # STATUS_INSUFFICIENT_RESOURCES (0xc000009a),
    # STATUS_IO_TIMEOUT (0xc00000b5), etc.
    "unexpected status from the server",
    "unknown_enum",
    "status_no_memory",
    "insufficient_resources",
    "io_timeout",
    "unexpected_network_error",
    # --- General SMB errors ---
    "smb response error",
    "server disconnected",
    "tree disconnect",
]


# ============================================================================
# Internal Helper Functions
# ============================================================================

def _is_retryable_error(exception):
    """
    Check if an exception is a retryable SMB error by inspecting its message.
    
    smbprotocol raises its own exception types (SMBConnectionClosed,
    SMBOSError, etc.) that don't inherit from standard Python exceptions
    like ConnectionError or TimeoutError. We detect these by their error
    message content.
    """
    error_msg = str(exception).lower()
    return any(phrase in error_msg for phrase in _RETRYABLE_ERROR_PHRASES)


def _verify_file_exists(full_path, connection_cache=None):
    """
    Post-write verification: confirm the file was actually written to the SMB share.
    
    Uses smbclient.stat() to verify the file exists and has non-zero size.
    This is a safety net — it catches the case where open_file()/write() 
    returned without error but the data was never committed to disk.
    
    Returns:
        True if verified, False if verification could not be confirmed.
        Does NOT raise exceptions — this is a best-effort check.
    """
    try:
        kwargs = {}
        if connection_cache is not None:
            kwargs["connection_cache"] = connection_cache
        
        stat_result = smbclient.stat(full_path, **kwargs)
        if stat_result.st_size > 0:
            logger.info(
                f"Post-write verification passed: {full_path} "
                f"(size={stat_result.st_size} bytes)"
            )
            return True
        else:
            logger.warning(
                f"Post-write verification WARNING: file exists but size is 0: "
                f"{full_path}"
            )
            return False
    except Exception as e:
        logger.warning(
            f"Post-write verification could not confirm file: {full_path}: {e}"
        )
        return False


def _smb_operation_with_retry(operation_func, username, password, operation_name):
    """
    Execute an SMB operation with per-operation connection isolation and retry logic.
    
    Strategy:
      1. Create a FRESH, ISOLATED connection cache for each attempt.
         This prevents concurrent requests from interfering with each other
         (the root cause of "SMB socket was closed" errors under load).
      2. Set a socket-level timeout as a safety net.
      3. Execute the operation using the isolated cache.
      4. On retryable errors (timeout, connection, SMB-specific), wait and retry.
      5. On non-retryable errors (permission, path not found), fail immediately.
      6. Always clean up the per-operation cache in the finally block.
    
    Args:
        operation_func: A callable that accepts (connection_cache) and performs
                        the SMB operation using that cache.
        username:       SMB username for ClientConfig.
        password:       SMB password for ClientConfig.
        operation_name: Human-readable name for log messages.
    
    Returns:
        The return value of operation_func.
    
    Raises:
        Exception: After all retries are exhausted, or on non-retryable errors.
    """
    last_exception = None

    for attempt in range(MAX_RETRIES):
        # --- Delay before retries (not before the first attempt) ---
        if attempt > 0:
            delay = RETRY_DELAYS[attempt]
            logger.warning(
                f"Retry {attempt}/{MAX_RETRIES - 1} for {operation_name} "
                f"after {delay}s delay"
            )
            time.sleep(delay)

        # --- Create a FRESH, per-operation connection cache ---
        # This is the key fix for concurrent access: each request gets its
        # own isolated connection, so reset_connection_cache() in one thread
        # cannot kill connections being used by another thread.
        connection_cache = {}

        # --- Set socket timeout to prevent indefinite hangs ---
        old_timeout = socket.getdefaulttimeout()
        socket.setdefaulttimeout(SMB_TIMEOUT)

        try:
            # Register credentials (global config, but harmless for concurrency
            # since all requests use the same credentials)
            smbclient.ClientConfig(username=username, password=password)

            logger.info(
                f"Attempt {attempt + 1}/{MAX_RETRIES} for {operation_name} "
                f"(using isolated connection cache)"
            )

            # Execute the actual SMB operation with the isolated cache
            result = operation_func(connection_cache)
            return result

        except PermissionError as e:
            # Non-retryable: credentials won't fix themselves on retry
            # MUST come before OSError catch since PermissionError is a subclass
            logger.error(
                f"SMB permission denied (non-retryable): {e}", exc_info=True
            )
            raise Exception(
                f"{operation_name} failed: Authentication failed or "
                f"insufficient permissions"
            ) from e

        except FileNotFoundError as e:
            # Non-retryable: path issues won't fix themselves on retry
            # MUST come before OSError catch since FileNotFoundError is a subclass
            logger.error(
                f"SMB path not found (non-retryable): {e}", exc_info=True
            )
            raise Exception(
                f"{operation_name} failed: Share or directory not found - {e}"
            ) from e

        except AttributeError as e:
            # Non-retryable: module/config issues
            logger.error(
                f"SMB module error (non-retryable): {e}", exc_info=True
            )
            raise Exception(
                f"{operation_name} failed: Client configuration error - {e}"
            ) from e

        except (TimeoutError, ConnectionError, OSError) as e:
            # Retryable: stale connection, timeout, or OS-level socket error
            # NOTE: PermissionError and FileNotFoundError are subclasses of 
            # OSError but are caught above as non-retryable.
            last_exception = e
            logger.error(
                f"Attempt {attempt + 1}/{MAX_RETRIES} failed for {operation_name}: "
                f"{type(e).__name__}: {e}"
            )
            continue

        except Exception as e:
            # Check if this is a retryable SMB-specific error (e.g.,
            # smbprotocol.exceptions.SMBConnectionClosed which doesn't
            # inherit from standard Python exceptions)
            if _is_retryable_error(e):
                last_exception = e
                logger.error(
                    f"Attempt {attempt + 1}/{MAX_RETRIES} failed for "
                    f"{operation_name} (retryable SMB error): "
                    f"{type(e).__name__}: {e}"
                )
                continue

            # Truly non-retryable unknown error
            logger.error(
                f"Unexpected error in {operation_name}: {e}", exc_info=True
            )
            raise Exception(f"{operation_name} failed: {e}") from e

        finally:
            # Always restore original socket timeout
            socket.setdefaulttimeout(old_timeout)

            # Clean up ONLY this operation's isolated connection cache
            try:
                smbclient.reset_connection_cache(connection_cache=connection_cache)
            except Exception:
                pass

    # --- All retries exhausted ---
    logger.error(
        f"{operation_name} failed after {MAX_RETRIES} attempts. "
        f"Last error: {type(last_exception).__name__}: {last_exception}"
    )
    raise Exception(
        f"{operation_name} failed after {MAX_RETRIES} attempts: {last_exception}"
    ) from last_exception


# ============================================================================
# Public API — File Write Functions
# ============================================================================

def create_file_in_smb(share_path, username, password, file_path, file_content):
    """
    Create or overwrite a file in SMB share with per-operation connection
    isolation, retry logic, and post-write verification.
    
    Args:
        share_path:   SMB share path (e.g., '//server/share/')
        username:     SMB username
        password:     SMB password
        file_path:    Relative file path within share
        file_content: Content to write to file
        
    Returns:
        True if successful
        
    Raises:
        Exception: With detailed error message for various failure scenarios
    """
    full_path = share_path + file_path
    logger.info(f"Initiating SMB file upload: {full_path}")

    def _do_write(connection_cache):
        logger.info(f"Opening SMB file: {full_path}")
        with smbclient.open_file(full_path, mode='w',
                                 connection_cache=connection_cache) as file:
            bytes_written = file.write(file_content)
            logger.info(f"Written {bytes_written} bytes to {full_path}")

        # Post-write verification using the same connection
        _verify_file_exists(full_path, connection_cache=connection_cache)

        logger.info(f"File created successfully in SMB: {file_path}")
        return True

    return _smb_operation_with_retry(
        operation_func=_do_write,
        username=username,
        password=password,
        operation_name=f"create_file_in_smb({file_path})"
    )


def clean_eml_content(raw_eml_str: str) -> str:
    """Clean EML content by normalizing line endings and removing trailing quotes."""
    # Remove any trailing quote characters after final boundary
    if raw_eml_str.strip().endswith('--boundary123--"'):
        raw_eml_str = raw_eml_str.strip()[:-1]  # remove trailing quote

    # Normalize line endings to CRLF
    raw_eml_str = raw_eml_str.replace('\r\n', '\n')  # normalize first
    raw_eml_str = raw_eml_str.replace('\n', '\r\n')

    return raw_eml_str


def create_audio_file_in_smb(share_path, username, password, file_path, file_content):
    """
    Create or overwrite an audio file in SMB share with per-operation connection
    isolation, retry logic, and post-write verification.
    
    Args:
        share_path:   SMB share path (e.g., '//server/share/')
        username:     SMB username
        password:     SMB password
        file_path:    Relative file path within share
        file_content: EML content to write to file
        
    Returns:
        True if successful
        
    Raises:
        Exception: With detailed error message for various failure scenarios
    """
    full_path = share_path + file_path
    logger.info(f"Initiating SMB audio file upload: {full_path}")

    # Clean the EML content before retry loop (deterministic, no point repeating)
    logger.info(f"Cleaning EML content for audio file: {file_path}")
    cleaned_eml = clean_eml_content(file_content)

    def _do_write(connection_cache):
        logger.info(f"Opening SMB file for audio upload: {full_path}")
        with smbclient.open_file(full_path, mode='wb',
                                 connection_cache=connection_cache) as file:
            bytes_written = file.write(cleaned_eml.encode('utf-8'))
            logger.info(f"Written {bytes_written} bytes to {full_path}")

        # Post-write verification using the same connection
        _verify_file_exists(full_path, connection_cache=connection_cache)

        logger.info(f"Audio file created successfully in SMB: {file_path}")
        return True

    return _smb_operation_with_retry(
        operation_func=_do_write,
        username=username,
        password=password,
        operation_name=f"create_audio_file_in_smb({file_path})"
    )


def upload_attachments_to_smb(share_path, username, password, eml_file_path, eml_content):
    """
    Upload complete EML file with attachments to SMB share with per-operation
    connection isolation, retry logic, and post-write verification.
    
    Args:
        share_path:    SMB share path (e.g., '//server/share/')
        username:      SMB username
        password:      SMB password
        eml_file_path: Relative file path within share for the EML file
        eml_content:   EML file content (including attachments)
        
    Raises:
        Exception: With detailed error message for various failure scenarios
    """
    # Construct full SMB path
    normalized_path = eml_file_path.lstrip("\\/")
    full_smb_path = share_path.rstrip("\\/") + '/' + normalized_path
    logger.info(f"Initiating SMB EML upload with attachments: {full_smb_path}")

    # Parse EML to log attachment info (before retry loop — deterministic)
    msg = BytesParser(policy=policy.default).parsebytes(eml_content.encode('utf-8'))
    attachment_count = 0
    for part in msg.iter_attachments():
        filename = part.get_filename()
        if filename:
            logger.info(f"EML contains attachment: {filename}")
            attachment_count += 1
        else:
            logger.warning("Found attachment with no filename.")
    logger.info(f"Total attachments in EML: {attachment_count}")

    def _do_write(connection_cache):
        logger.info(f"Uploading EML to: {full_smb_path}")
        with smbclient.open_file(full_smb_path, mode='wb',
                                 connection_cache=connection_cache) as file:
            bytes_written = file.write(eml_content.encode('utf-8'))
            logger.info(f"Written {bytes_written} bytes to {full_smb_path}")

        # Post-write verification using the same connection
        _verify_file_exists(full_smb_path, connection_cache=connection_cache)

        logger.info(
            f"Uploaded complete EML (with {attachment_count} attachments) "
            f"to SMB: {full_smb_path}"
        )
        return True

    return _smb_operation_with_retry(
        operation_func=_do_write,
        username=username,
        password=password,
        operation_name=f"upload_attachments_to_smb({eml_file_path})"
    )


# ============================================================================
# Public API — File Read Function
# ============================================================================

def read_file_in_smb(share_path, username, password, file_path):
    """
    Read a file from SMB share with per-operation connection isolation,
    retry logic, and timeout protection.
    
    Args:
        share_path: SMB share path
        username:   SMB username
        password:   SMB password
        file_path:  Relative file path within share
        
    Returns:
        Base64-encoded string of file contents
        
    Raises:
        Exception: With detailed error message for various failure scenarios
    """
    full_path = share_path + file_path
    logger.info(f"Initiating SMB file read: {full_path}")

    def _do_read(connection_cache):
        logger.info(f"Opening SMB file for reading: {full_path}")
        with smbclient.open_file(full_path, mode='rb',
                                 connection_cache=connection_cache) as file:
            data = file.read()

        logger.info(f"Read {len(data)} bytes from {full_path}")

        # Encode the data in base64
        base64_data = base64.b64encode(data).decode('utf-8')
        logger.info(f"File read successfully from SMB: {file_path}")
        return base64_data

    return _smb_operation_with_retry(
        operation_func=_do_read,
        username=username,
        password=password,
        operation_name=f"read_file_in_smb({file_path})"
    )