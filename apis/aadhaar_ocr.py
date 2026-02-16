import json, os, re, uuid, base64

# 🔥 FIX 1: Load Document AI vars FIRST
project_id = os.getenv("PROJECT_ID")
location = os.getenv("LOCATION")
processor_id = os.getenv("PROCESSOR_ID")

# 🔥 FIX 2: Load GPT vars with defaults
gpt_provider = os.getenv("GPT_PROVIDER", "azure")  # Default to azure
openai_key = os.getenv("OPENAI_KEY")
azure_key = os.getenv("AZURE_OPENAI_API_KEY")
azure_endpoint = os.getenv("AZURE_OPENAI_ENDPOINT")

from openai import AzureOpenAI, OpenAI
from pdf2image import convert_from_path

# 🔥 FIX 3: Create GPT client with fallback
if gpt_provider == "openai" and openai_key:
    client = OpenAI(api_key=openai_key)
    model_name = os.getenv("OPENAI_MODEL_NAME", "gpt-4o-mini")
elif gpt_provider == "azure" and azure_key and azure_endpoint:
    client = AzureOpenAI(
        api_key=azure_key,
        api_version="2025-01-01-preview",
        azure_endpoint=azure_endpoint
    )
    model_name = os.getenv("AZURE_OPENAI_MODEL_NAME", "gpt-4o-mini")
else:
    print(f"[ERROR] Invalid GPT config: provider={gpt_provider}, azure_key={bool(azure_key)}, endpoint={bool(azure_endpoint)}")
    raise ValueError("GPT client initialization failed")

print(f"[INFO] GPT client ready: {gpt_provider}/{model_name}")

# Now import utils (they use global project_id/location/processor_id)
from utils.detect_document_text import detect_document_text
from utils.identify_pdf import split_pdf_and_identify
from utils.label_image import label_image

# ---- all your helper functions remain SAME ----
# isAadhaarcard, preprocess, extract_name_from_text, etc
# aadhaar_regex, identify_file, pick_english_or_original, is_masked_address
# (keep exactly as you sent, no change)

def success(data, pages):
    response_data = {
        "status": 200,
        "statusMessage": "Success",
        "totalPages": pages,
        "message": "Aadhaar processed successfully.",
        "detectedDetails": data
    }
    return {
        "statusCode": 200,
        "headers": {
            "Content-Type": "application/json",
            "Access-Control-Allow-Origin": "*"
        },
        "body": json.dumps(response_data)
    }

def resp(code, status, msg):
    response_data = {
        "status": code,
        "statusMessage": status,
        "message": msg
    }
    return {
        "statusCode": code,
        "headers": {
            "Content-Type": "application/json",
            "Access-Control-Allow-Origin": "*"
        },
        "body": json.dumps(response_data)
    }

def isAadhaarcard(text):
    aadhar_keywords = ["www.uidai.gov.in", "uidai", "aadhaar", "unique identification", "government of india", "भारत सरकार", "help@uidai", "आधार", "मेरी पहचान", "भारतीय विशिष्ट", "मेरा आधार", "आम आदमी का अधिकार", "vid", "આધાર", "ಆಧಾರ್", "ஆதார்", "ఆధార్", "ആധാർ", "ਆਧਾਰ"]
    
    keyword_count = 0
    for keyword in aadhar_keywords:
        if any(keyword.lower() in value.lower() for value in text.split("\n")):
            keyword_count += 1
            
    if keyword_count >= 2:
        return True
    aadhaar_pattern = r'\b(?:\d[ ]*){12}\b'

    aadhaar_match = re.search(aadhaar_pattern, text)

    if "address" in text.lower() and aadhaar_match:
        return True
    return False

def preprocess(text):
    text = re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]', '', text)

    aadhaar_pattern = r'\b(?:\d[ ]*){12}\b'
    aadhaar_match = re.search(aadhaar_pattern, text)

    unwanted_numbers = ["18003001947", "1800 300 1947", "1800300 1947", "1800 3001947", "1947", "1847"]
    for num in unwanted_numbers:
        if aadhaar_match:
            curr_aadhaar_num = re.sub(r'\s+', '', aadhaar_match.group(0))
            if num in curr_aadhaar_num:
                continue
        text = text.replace(num, '')
    
    result = {
        "gender": "NA", 
        "VID": "NA", 
        "aadhaarNumber": "NA",
        "extracted_text":None
    }

    gender_match = re.search(r'\b(Male|Female)\b', text, re.IGNORECASE)
    if gender_match:
        result["gender"] = gender_match.group(0)
        text = re.sub(r'\b(Male|Female)\b', '', text, flags=re.IGNORECASE)

    vid_pattern = r'\b(?:\d{16}|\d{4} \d{4} \d{4} \d{4}|\d{4} \d{8} \d{4}|\d{8} \d{8}|\d{4} \d{4} \d{8}|\d{8} \d{4} \d{4}|\d{12} \d{4}|\d{4} \d{12})\b'
    vid_match = re.search(vid_pattern, text)
    if vid_match:
        result["VID"] = vid_match.group(0).replace(' ', '')
        text = re.sub(vid_pattern, '', text)

    masked_aadhaar_pattern = r'(X{4,8}|\*{4,8})(\d{4})'  # e.g. XXXXXXXX1234 or ****1234

    aadhaar_match = re.search(aadhaar_pattern, text)
    masked_match = re.search(masked_aadhaar_pattern, text)

    if aadhaar_match:
        result["aadhaarNumber"] = re.sub(r'\s+', '', aadhaar_match.group(0))
        text = re.sub(aadhaar_pattern, '', text)
    elif masked_match:
        masked_portion = masked_match.group(1)  # e.g., XXXXXXXX or ********
        visible_portion = masked_match.group(2)  # last 4 digits visible
        # Preserve masked portion as-is and append visible digits
        result["aadhaarNumber"] = masked_portion + visible_portion
        text = re.sub(masked_aadhaar_pattern, '', text)

    text = re.sub(r'\n+', '\n', text).strip()
    result["extracted_text"] = text

    return result

def is_masked_address(addr):
    if not addr or addr.strip().upper() in ["NA", "MASKED", "NOT AVAILABLE"]:
        return True

    # Masked addresses often have format "Bengaluru-560 001", i.e., "city-PIN"
    masked_city_pin_pattern = r'^[A-Za-z \.\'-]+[-–, ]+\d{3}\s?\d{3}$'
    if re.match(masked_city_pin_pattern, addr.strip()):
        return True

    # Only pincode, or only state/city
    just_pin = re.match(r'^\d{3}\s?\d{3}$', addr.strip())
    just_city = len(addr.strip().split()) <= 2 and any(c.isalpha() for c in addr) and any(d.isdigit() for d in addr)
    if just_pin or just_city:
        return True

    # Pattern for all asterisks, X's, or hyphens
    if re.match(r'^[-*Xx\s]+$', addr.strip()):
        return True

    # "PIN-560001" style
    if addr.strip().lower().startswith('pin-') or addr.strip().lower().startswith('pin :'):
        return True

    # Extra: address is less than 8 characters and contains at least one digit (usually city or pin only)
    if len(addr.strip()) < 8 and any(d.isdigit() for d in addr):
        return True

    return False

def extract_name_from_text(text):
    lines = [line.strip() for line in text.split('\n') if line.strip()]
    name = "NA"

    for i, line in enumerate(lines):
        if re.search(r'(DOB|DoB|D.O.B|जन्म\s*तारीख)', line, re.IGNORECASE):
            # Name is usually one line above DOB
            if i > 0:
                possible_name = lines[i - 1]
                # Avoid header lines
                if not re.search(r'(government|india|bharat|भारत)', possible_name, re.IGNORECASE):
                    name = possible_name
            break
    return name

    
def pick_english_or_original(value):
    """
    Attempts to return the best English representation of the input value.
    - Selects the longest English-containing line (prioritizing quality).
    - If no single good English line found, extracts all English substrings joined.
    - Otherwise, returns original value (e.g., Hindi).
    """
    if not value or value == "NA":
        return value

    lines = [line.strip() for line in value.split('\n') if line.strip()]
    
    # Filter lines containing at least one English letter
    english_lines = [line for line in lines if re.search(r'[A-Za-z]', line)]
    
    if english_lines:
        # Pick the longest English-containing line (heuristic: likely the full English name/address)
        longest_line = max(english_lines, key=len)
        return longest_line

    # No English line? Try extract all English substrings anywhere in value as fallback
    english_substrings = re.findall(r'[A-Za-z][A-Za-z0-9\s,.-]*', value)
    if english_substrings:
        joined = " ".join(english_substrings).strip()
        if joined:
            return joined

    # Fallback to original if no English found
    return value

def aadhaar_regex(extracted_text):
    
    extracted_details=preprocess(extracted_text)
    extracted_text=extracted_details['extracted_text']
    response = client.chat.completions.create(
        model=model_name,
        messages=[
            {
                'role': 'system',
                'content': (
                    "You are a helpful assistant for extracting details from OCR-generated Aadhaar text. "
                    "Extract the following fields from the text:\n"
                    "- 'name'\n"
                    "- 'dateOfBirth'\n"
                    "- 'aadhaarNumber'\n"
                    "- 'fatherOrHusbandName'\n"
                    "- 'address'\n"
                    "- 'gender'\n"

                    "### Extraction Rules:\n"
                    "- If any field is missing, masked, blurred, or unclear, return 'NA'.\n"
                    "- For 'aadhaarNumber':\n"
                    "  - If a complete 12-digit Aadhaar number is visible, extract and return it as is.\n"
                    "  - If only partial digits are visible, return only those digits.\n"

                    "- For 'address':\n"
                    "  - Extract the full postal address including street, building, locality, city, and pin code.\n"
                    "  - If the address is masked, blurred, missing, or incomplete such that only city and pin code or very short fragments are visible, return 'NA'.\n"
                    "  - Do not return only the city or pin code as an address.\n"
                    "  - Never use or extract any header/footer, contact information, or government entity names as the address.\n"
                    "  - If in doubt about address completeness, return 'NA'.\n"

                    "- If the father or husband's name appears embedded in the address field as 'S/O', 'W/O', or similar, extract it separately under 'fatherOrHusbandName' field and not in the name field.\n"

                    "IMPORTANT:\n"
                    "- If the document contains information in both English and Hindi (or any regional language), extract and return ONLY the English version of each field ('name', 'fatherOrHusbandName', 'address').\n"
                    "- Do NOT return Hindi or regional language text if English text is available for that field.\n"
                    "- If English text is completely missing for any field, return 'NA' for that field.\n"

                    "- Ensure the output strictly follows this JSON format:\n"
                    "{\n"
                    "  \"name\": \"...\",\n"
                    "  \"dateOfBirth\": \"...\",\n"
                    "  \"aadhaarNumber\": \"...\",\n"
                    "  \"fatherOrHusbandName\": \"...\",\n"
                    "  \"address\": \"...\",\n"
                    "  \"gender\": \"...\"\n"
                    "}\n"
                    "- Output only the extracted JSON, without additional formatting, commentary, or explanations."
                )

            },
            {
                'role': 'user',
                'content': (
                    f"Extract Name, Date of Birth, Aadhaar Number, FatherOrHusbandName, and Address from the following OCR text:\n"
                    f"{extracted_text}\n"
                    "For the Aadhaar number:\n"
                    "- If a complete 12-digit number is visible, extract and return it as is.\n"
                    "- If the digits are visible partially return only them.\n"
                    "Output in strict JSON format."
                )
            }
        ]
    )
    
    content = response.choices[0].message.content.strip().replace("```json", "").replace("```", "")
    content = json.loads(content)

    # Fallback logic for name
    if content.get("name") in [None, "", "NA"]:
        content["name"] = extract_name_from_text(extracted_details["extracted_text"])

    # Other fields
    if content.get("aadhaarNumber") != "NA":
        content["aadhaarNumber"] = content["aadhaarNumber"].replace(" ", "")
    if content.get("gender", "").lower() not in ['male', 'female']:
        content["gender"] = extracted_details["gender"]

    content["VID"] = extracted_details["VID"]
    if extracted_details["aadhaarNumber"] != "NA":
        content["aadhaarNumber"] = extracted_details["aadhaarNumber"]

    return content


def identify_file(error_or_file_path):
    """Identifies the file"""
    
    file_path = error_or_file_path
    
    try:
        if file_path.endswith(("jpg", "jpeg", "png", "JPG", "JPEG", "PNG")):
            labels = label_image(file_path)
            if "Others" in labels:
                labels.remove("Others")

            unique_list = []

            for label in labels:
                if not label in unique_list:
                    unique_list.append(label)

            return {
                "detectedFiles": unique_list
            }

        elif file_path.endswith((".pdf", ".PDF")):
            labels = split_pdf_and_identify(file_path)
            # os.remove(file_path)
            if labels[0] == "PageLimitError":
                return "PageLimitError"

            else:
                if "Others" in labels:
                    labels.remove("Others")

                unique_list = []

                for label in labels:
                    if not label in unique_list:
                        unique_list.append(label)

                return {
                    "detectedFiles": unique_list
                }

    except Exception as e:
        print("Error: ", e)

# ---------------- LAMBDA ENTRY ----------------

def handle_aadhaar(event):
    """Lambda entry point - expects {"file_path": "/tmp/xxx.jpg"}"""
    
    # Extract file_path with validation
    if "file_path" not in event:
        return resp(400, "Bad request", "file_path required")
    
    file_path = event["file_path"]
    
    # 🔍 DEBUG - Add these lines temporarily
    print(f"[DEBUG] handle_aadhaar received file_path: '{file_path}'")
    print(f"[DEBUG] File exists: {os.path.exists(file_path)}")
    print(f"[DEBUG] File size: {os.path.getsize(file_path) if os.path.exists(file_path) else 0}")
    
    if not os.path.exists(file_path):
        return resp(400, "Bad request", f"File not found: {file_path}")
    
    # Identify file type
    detected_files = identify_file(file_path)
    print("Detected Files====>>>", detected_files)
    if detected_files == "PageLimitError":
        try: os.remove(file_path)
        except: pass
        return resp(400, "Bad request", "Page limit exceed. Only 2 pages allowed.")

    labels = detected_files.get("detectedFiles", [])
    if "Aadhaar card" not in labels:
        try: os.remove(file_path)
        except: pass
        return resp(400, "Bad request", "Uploaded file is not an Aadhaar card")

    # OCR Processing
    try:
        if file_path.lower().endswith((".jpg", ".jpeg", ".png")):
            mime = "image/jpeg" if file_path.lower().endswith(("jpg","jpeg")) else "image/png"
            print(f"[DEBUG] DocumentAI: project={project_id}, loc={location}, proc={processor_id}")
            if not all([project_id, location, processor_id]):
                try: os.remove(file_path)
                except: pass
                return resp(400, "Config Error", f"Missing DocumentAI env: {project_id=}, {location=}, {processor_id=}")

            extracted_text = detect_document_text(project_id, location, processor_id, file_path, mime)
            print("Extracted Text====>>>", extracted_text)
            if not isAadhaarcard(extracted_text):
                try: os.remove(file_path)
                except: pass
                return resp(400, "Bad request", "Not Aadhaar")

            data = aadhaar_regex(extracted_text)
            try: os.remove(file_path)
            except: pass
            return success(data, 1)

        if file_path.lower().endswith(".pdf"):
            images = convert_from_path(file_path, dpi=200, fmt='jpeg', first_page=1, last_page=2)
            if len(images) > 2:
                try: os.remove(file_path)
                except: pass
                return resp(413, "Too Large", "Max 2 pages allowed")

            results = []
            for img in images:
                tmp = f"/tmp/{uuid.uuid4()}.jpg"
                img.save(tmp)
                text = detect_document_text(project_id, location, processor_id, tmp, "image/jpeg")
                try: os.remove(tmp)
                except: pass
                results.append(aadhaar_regex(text))

            try: os.remove(file_path)
            except: pass
            return success(results, len(results))

    except Exception as e:
        try: os.remove(file_path)
        except: pass
        return resp(500, "Error", str(e))
