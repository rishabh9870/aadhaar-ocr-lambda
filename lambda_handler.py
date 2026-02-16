import json
import base64
import tempfile
import os
import traceback
from io import BytesIO
from cgi import FieldStorage, parse_header
from apis.aadhaar_ocr import handle_aadhaar

def parse_multipart(event):
    """Parse multipart/form-data from API Gateway event"""
    body = event['body']
    headers = event.get('headers', {})
    
    # Handle base64 encoding (API Gateway v2)
    is_base64 = event.get('isBase64Encoded', False)
    if is_base64:
        raw_body = base64.b64decode(body)
    else:
        raw_body = body.encode('utf-8')
    
    content_type = headers.get('content-type', '').lower()
    
    print(f"📥 Multipart: {content_type}, size: {len(raw_body)} bytes")
    
    # Parse using cgi (standard library, no dependencies)
    fp = BytesIO(raw_body)
    fs = FieldStorage(
        fp=fp,
        environ={'REQUEST_METHOD': 'POST'},
        headers={'content-type': content_type},
        keep_blank_values=True
    )
    
    form_data = {}
    files = {}
    
    for field in fs.list or []:
        if field.filename:
            # File field - extract bytes BUT keep FieldStorage object for filename
            files[field.name] = {
                'content': field.file.read(),
                'filename': field.filename,
                'field': field
            }
        else:
            # Text field
            form_data[field.name] = field.value
    
    print(f"📋 Parsed: {len(files)} files, {len(form_data)} fields")
    return form_data, files, fs

def lambda_handler(event, context):
    file_path = None
    try:
        print("🔥 AADHAAR OCR LAMBDA START")
        print(f"RAW EVENT KEYS: {list(event.keys())}")
        print(f"CONTENT-TYPE: {event.get('headers', {}).get('content-type', 'N/A')}")
        
        # Check for body
        if 'body' not in event or not event['body']:
            return {
                'statusCode': 400,
                'headers': {'Content-Type': 'application/json'},
                'body': json.dumps({
                    'status': 400,
                    'statusMessage': 'Bad Request',
                    'message': 'No body provided'
                })
            }
        
        # Parse multipart/form-data
        form_data, files, fs = parse_multipart(event)
        
        # Extract file (Postman sends as 'file' field)
        if 'file' not in files or not files['file']:
            return {
                'statusCode': 400,
                'headers': {'Content-Type': 'application/json'},
                'body': json.dumps({
                    'status': 400,
                    'statusMessage': 'Bad Request',
                    'message': 'No file found in multipart form',
                    'files': list(files.keys()) if files else [],
                    'form_data': form_data
                })
            }
        
        file_data = files['file']
        file_bytes = file_data['content']
        print(f"📁 File extracted: {len(file_bytes)} bytes")
        
        # Determine extension from content-type or FieldStorage filename
        headers = event.get('headers', {})
        content_type = headers.get('content-type', '').lower()
        filename = file_data['filename'].lower() if file_data.get('filename') else ''
        
        print(f"📋 Detected: content_type={content_type}, filename={filename}")
        suffix = '.pdf' if ('pdf' in content_type or filename.endswith('.pdf')) else '.jpg'
        print(f"📄 Using suffix: {suffix}")
        
        # Create temp file
        with tempfile.NamedTemporaryFile(delete=False, suffix=suffix, dir='/tmp') as tmp:
            tmp.write(file_bytes)
            file_path = tmp.name
        
        print(f"💾 Temp file: {file_path}")
        
        # Call your OCR handler
        print("🔍 Running Aadhaar OCR...")
        ocr_result = handle_aadhaar({'file_path': file_path})
        print("OCR Result====>>>", ocr_result)
        
        if ocr_result is None:
            return {
                'statusCode': 500,
                'headers': {'Content-Type': 'application/json'},
                'body': json.dumps({
                    'status': 500,
                    'statusMessage': 'OCR Error',
                    'message': 'OCR failed - check Google Cloud credentials'
                })
            }
        
        print("✅ OCR SUCCESS")
        # 🔥 RETURN DIRECTLY - ocr_result already has correct Lambda format
        return ocr_result
        
    except Exception as e:
        error_msg = f"Lambda error: {str(e)}"
        print(f"💥 {error_msg}")
        print(traceback.format_exc())
        return {
            'statusCode': 500,
            'headers': {
                'Content-Type': 'application/json',
                'Access-Control-Allow-Origin': '*'
            },
            'body': json.dumps({
                'status': 500,
                'statusMessage': 'Internal Server Error',
                'message': error_msg
            })
        }
    
    finally:
        # Cleanup temp file
        if file_path and os.path.exists(file_path):
            try:
                os.unlink(file_path)
                print(f"🧹 Cleaned: {file_path}")
            except Exception as e:
                print(f"⚠️ Cleanup failed: {e}")
