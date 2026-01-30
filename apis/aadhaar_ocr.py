import json, os, re, uuid, base64
from openai import AzureOpenAI, OpenAI
from pdf2image import convert_from_path

from utils.detect_document_text import detect_document_text
from utils.identify_pdf import split_pdf_and_identify
from utils.label_image import label_image
from utils.upload import upload_file_from_event
from utils.upload import *

# ENV
gpt_provider = os.getenv("GPT_PROVIDER")

if gpt_provider == "openai":
    client = OpenAI(api_key=os.getenv("OPENAI_KEY"))
    model_name = os.getenv("OPENAI_MODEL_NAME")
elif gpt_provider == "azure":
    client = AzureOpenAI(
        api_key=os.getenv("AZURE_OPENAI_API_KEY"),
        api_version="2025-01-01-preview",
        azure_endpoint=os.getenv("AZURE_OPENAI_ENDPOINT")
    )
    model_name = os.getenv("AZURE_MODEL_NAME")

project_id = os.getenv("PROJECT_ID")
location = os.getenv("LOCATION")
processor_id = os.getenv("PROCESSOR_ID")

# ---- all your helper functions remain SAME ----
# isAadhaarcard, preprocess, extract_name_from_text, etc
# aadhaar_regex, identify_file, pick_english_or_original, is_masked_address
# (keep exactly as you sent, no change)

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
    # ✅ LAMBDA VERSION - NO upload_file_from_event
    if "file_path" in event:
        file_path = event["file_path"]
    else:
        # Lambda doesn't need this - file_path comes from lambda_handler
        raise ValueError("file_path required for Lambda")
    
    # REST OF YOUR CODE REMAINS EXACTLY SAME
    detected_files = identify_file(file_path)
    if detected_files == "PageLimitError":
        os.remove(file_path)
        return resp(400, "Bad request", "Page limit exceed. Only 2 pages allowed.")

    labels = detected_files.get("detectedFiles", [])
    if "Aadhaar card" not in labels:
        os.remove(file_path)
        return resp(400, "Bad request", "Uploaded file is not an Aadhaar card")

    # YOUR EXISTING OCR LOGIC (UNCHANGED)
    try:
        if file_path.lower().endswith((".jpg", ".jpeg", ".png")):
            mime = "image/jpeg" if file_path.lower().endswith(("jpg","jpeg")) else "image/png"
            extracted_text = detect_document_text(project_id, location, processor_id, file_path, mime)
            if not isAadhaarcard(extracted_text):
                os.remove(file_path)
                return resp(400,"Bad request","Not Aadhaar")

            data = aadhaar_regex(extracted_text)
            os.remove(file_path)
            return success(data,1)

        if file_path.lower().endswith(".pdf"):
            # FIX pdf2image memory issue for Lambda
            images = convert_from_path(file_path, dpi=200, fmt='jpeg', first_page=1, last_page=2)
            if len(images) > 2:
                os.remove(file_path)
                return resp(413,"Too Large","Max 2 pages allowed")

            results=[]
            for img in images:
                tmp = f"/tmp/{uuid.uuid4()}.jpg"
                img.save(tmp)
                text = detect_document_text(project_id, location, processor_id, tmp, "image/jpeg")
                os.remove(tmp)
                results.append(aadhaar_regex(text))

            os.remove(file_path)
            return success(results,len(results))

    except Exception as e:
        try: os.remove(file_path)
        except: pass
        return resp(500,"Error",str(e))



def resp(code,status,msg):
    return {
        "statusCode": code,
        "headers":{"Content-Type":"application/json"},
        "body": json.dumps({
            "status":code,
            "statusMessage":status,
            "message":msg
        })
    }

def success(data,pages):
    return {
        "statusCode":200,
        "headers":{"Content-Type":"application/json"},
        "body": json.dumps({
            "status":200,
            "statusMessage":"Success",
            "totalPages":pages,
            "detectedDetails":data
        })
    }