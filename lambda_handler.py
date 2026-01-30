import json
import base64
import tempfile
import os
from apis.aadhaar_ocr import handle_aadhaar  # Now safe to import

def lambda_handler(event, context):
    print("✅ LAMBDA STARTED - FULL OCR VERSION")
    print(f"EVENT KEYS: {list(event.keys())}")
    
    if not event.get("body"):
        return {
            "statusCode": 400,
            "headers": {"Content-Type": "application/json"},
            "body": json.dumps({"error": "No body"})
        }
    
    try:
        # Handle API Gateway file upload
        is_base64 = event.get("isBase64Encoded", False)
        body = event["body"]
        
        if is_base64:
            file_bytes = base64.b64decode(body)
        else:
            file_bytes = body.encode()
        
        print(f"📁 File size: {len(file_bytes)} bytes")
        
        # Determine file extension from headers
        headers = event.get("headers", {})
        content_type = headers.get("content-type", "").lower()
        suffix = ".pdf" if "pdf" in content_type else ".jpg"
        
        # Save to /tmp (Lambda writable dir)
        tmp_file = tempfile.NamedTemporaryFile(delete=False, suffix=suffix, dir="/tmp")
        tmp_file.write(file_bytes)
        tmp_file.close()
        file_path = tmp_file.name
        
        print(f"💾 Temp file created: {file_path}")
        
        # 🎯 CALL YOUR AADHAAR OCR CODE
        ocr_result = handle_aadhaar({"file_path": file_path})
        
        # Cleanup
        try:
            os.unlink(file_path)
            print("🧹 Temp file cleaned")
        except:
            pass
            
        print("✅ OCR COMPLETE")
        return ocr_result
        
    except Exception as e:
        print(f"ERROR: {str(e)}")
        import traceback
        print(traceback.format_exc())
        return {
            "statusCode": 500,
            "headers": {"Content-Type": "application/json"},
            "body": json.dumps({"error": str(e)})
        }
