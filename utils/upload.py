import os, uuid, base64, json

TMP = "/tmp"
MAX_FILE_SIZE = 50 * 1024 * 1024

class UploadFileError(Exception): pass

def upload_file_from_event(event):
    """
    Handles file upload from Lambda event.
    Works with multipart/form-data sent via Postman or API Gateway.
    Saves file to /tmp and returns the path.
    """

    if event.get("isBase64Encoded"):
        # File sent as base64 (API Gateway default for binary)
        try:
            content_type = event["headers"].get("Content-Type") or event["headers"].get("content-type")
            body_bytes = base64.b64decode(event["body"])
            
            # Extract file extension from content-type
            ext = ""
            if content_type:
                if "pdf" in content_type.lower():
                    ext = ".pdf"
                elif "jpeg" in content_type.lower() or "jpg" in content_type.lower():
                    ext = ".jpg"
                elif "png" in content_type.lower():
                    ext = ".png"
            
            tmp_file = f"/tmp/{uuid.uuid4()}{ext}"
            with open(tmp_file, "wb") as f:
                f.write(body_bytes)
            return tmp_file

        except Exception as e:
            raise UploadFileError(f"Failed to decode file: {e}")

    # Optional: if event["body"] is raw JSON with base64 field
    if "body" in event and isinstance(event["body"], str):
        raise UploadFileError("No file detected in event body")

    raise UploadFileError("Unsupported upload format")
