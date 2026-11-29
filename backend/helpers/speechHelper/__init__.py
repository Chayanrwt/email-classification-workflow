import os
from azure.storage.blob import BlobServiceClient
import requests
from fastapi import HTTPException
import tempfile

from helpers.logger import get_logger, LogContext

logger = get_logger("speechHelper")

# Constants for Azure services
BLOB_CONN_STRING = os.getenv("BLOB_CONN_STRING")
BLOB_CONTAINER_NAME = os.getenv("BLOB_CONTAINER_NAME")
SPEECH_API_URL = os.getenv("SPEECH_API_URL")
SPEECH_API_KEY = os.getenv("SPEECH_API_KEY")

# Helper functions
def initialize_blob_service():
    """Initialize and return the BlobServiceClient."""
    with LogContext(logger, "initialize_blob_service"):
        try:
            connection_string = BLOB_CONN_STRING
            blob_service_client = BlobServiceClient.from_connection_string(connection_string)
            logger.info("✓ Blob service client initialized")
            return blob_service_client
        except Exception as e:
            logger.error(f"✗ Failed to initialize Blob service: {str(e)}", exc_info=True)
            raise HTTPException(status_code=500, detail=f"Error initializing Blob service: {str(e)}")

def download_blob_audio(blob_file_path: str):
    """Download audio file from Azure Blob Storage and save it to a temporary file."""
    with LogContext(
        logger, 
        "download_blob_audio",
        blob_path=blob_file_path,
        container=BLOB_CONTAINER_NAME
    ):
        try:
            # Initialize Blob service client
            blob_service_client = initialize_blob_service()
            blob_client = blob_service_client.get_blob_client(container=BLOB_CONTAINER_NAME, blob=blob_file_path)
            
            logger.info(f"Downloading blob", extra={"blob_path": blob_file_path})
            
            # Download the blob data
            blob_data = blob_client.download_blob()
            
            # Ensure that the blob is not empty
            if not blob_data:
                logger.warning(f"Blob is empty or does not exist", extra={"blob_path": blob_file_path})
                raise HTTPException(status_code=404, detail="Blob is empty or does not exist.")

            # Read all the data from the blob
            audio_data = blob_data.readall()

            # Check if the audio data was successfully downloaded
            if not audio_data:
                logger.error(f"Failed to read audio data from blob", extra={"blob_path": blob_file_path})
                raise HTTPException(status_code=500, detail="Failed to read audio data from the blob.")

            # Save the audio data to a temporary file
            with tempfile.NamedTemporaryFile(delete=False, suffix=".wav") as temp_audio_file:
                temp_audio_file.write(audio_data)  # Write the blob data to the temporary file
                temp_audio_file.close()  # Ensure the file is closed after writing
                
                logger.info(f"✓ Audio file saved to temporary location", extra={
                    "temp_file": temp_audio_file.name,
                    "audio_size_bytes": len(audio_data)
                })
                
                # Return the file path of the saved temporary file
                return temp_audio_file.name

        except HTTPException as http_err:
            raise http_err  # Propagate the HTTPException if raised
        except Exception as e:
            logger.error(f"Error downloading or saving blob: {str(e)}", extra={"blob_path": blob_file_path}, exc_info=True)
            raise HTTPException(status_code=500, detail=f"Error downloading or saving blob: {str(e)}")

def call_speech_api(temp_audio_file_path: str, filename):
    """Send audio data to Azure Speech API and return the transcribed text."""
    with LogContext(
        logger,
        "azure_speech_api_call",
        file_name=filename,
        api_url=SPEECH_API_URL
    ):
        url = SPEECH_API_URL

        # Properly formatted JSON string for the payload
        payload = {
            'definition': '''{
                "locales":["en-US"], 
                "profanityFilterMode": "Masked", 
                "channels": [0,1]
            }'''
        }

        # Prepare the file for upload
        files = [
            ('audio', (filename, open(temp_audio_file_path, 'rb'), 'audio/wav'))
        ]

        headers = {
            'Accept': 'application/json',
            'Ocp-Apim-Subscription-Key': SPEECH_API_KEY
        }

        try:
            logger.info(f"Sending audio to Speech API", extra={"file_name": filename})
            
            # Send the request to the API
            response = requests.post(url, headers=headers, data=payload, files=files)

            # Check for a successful response
            if response.status_code != 200:
                logger.error(f"Speech API request failed with status {response.status_code}", extra={
                    "status_code": response.status_code,
                    "response_text": response.text[:500]
                })
                raise HTTPException(status_code=response.status_code, detail=f"API request failed: {response.text}")

            # Parse the response
            response_json = response.json()

            # Extract the combined text from the response
            combined_text = response_json["combinedPhrases"][0]["text"]

            logger.info(f"✓ Speech transcription completed", extra={
                "transcription_length": len(combined_text),
                "file_name": filename
            })

            return combined_text

        except requests.exceptions.RequestException as e:
            logger.error(f"Error calling Speech API: {str(e)}", extra={"file_name": filename}, exc_info=True)
            raise HTTPException(status_code=500, detail=f"Error calling Speech API: {str(e)}")
        except KeyError as e:
            logger.error(f"Error parsing Speech API response - missing key: {str(e)}", extra={"file_name": filename}, exc_info=True)
            raise HTTPException(status_code=500, detail="Error parsing response from Speech API.")
