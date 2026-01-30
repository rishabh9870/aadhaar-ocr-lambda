import os
import base64
import vertexai
from vertexai.generative_models import GenerativeModel, Part, FinishReason, SafetySetting
import vertexai.preview.generative_models as generative_models

safety_settings = [
    SafetySetting(
        category=SafetySetting.HarmCategory.HARM_CATEGORY_HATE_SPEECH,
        threshold=SafetySetting.HarmBlockThreshold.BLOCK_ONLY_HIGH
    ),
    SafetySetting(
        category=SafetySetting.HarmCategory.HARM_CATEGORY_DANGEROUS_CONTENT,
        threshold=SafetySetting.HarmBlockThreshold.BLOCK_ONLY_HIGH
    ),
    SafetySetting(
        category=SafetySetting.HarmCategory.HARM_CATEGORY_SEXUALLY_EXPLICIT,
        threshold=SafetySetting.HarmBlockThreshold.BLOCK_ONLY_HIGH
    ),
    SafetySetting(
        category=SafetySetting.HarmCategory.HARM_CATEGORY_HARASSMENT,
        threshold=SafetySetting.HarmBlockThreshold.BLOCK_ONLY_HIGH
    )
]

def label_image(file_path):
    """Output detected labels"""
    image_path = file_path
    with open(image_path, 'rb') as image_file:
        image_data = image_file.read()
        
    image_base64 = base64.b64encode(image_data).decode('utf-8')

    image1 = Part.from_data(
        mime_type="image/jpeg",
        data=image_base64
    )

    generation_config = {
        "max_output_tokens": 8192,
        "temperature": 1,
        "top_p": 0.95,
    }

    vertexai.init(project="genus-wfm-410713", location="us-central1")
    model = GenerativeModel(
        "gemini-2.0-flash",
        system_instruction=["""You are a helpful assistant that specialises in identifying what
                            identification document is passed. You need to identify if it is Passport,
                            Aadhaar card, Voter ID, Pan Card, Driving License, Loan Agreement, Invoice, Mutual Fund Statement,
                            Property Document (like Sale Deed, Title Deed, Registration Paper), Bank Statement, Credit Card Statement,Balance Sheet, 
                            Vehicle Image (for axle or vehicle type analysis, e.g., car, truck, bus, trailer, heavy truck), 
                            Hakku Patra, Niveshana, Mane Hakku Patra, Possession Certificate, Tax Paid Receipt, Dradhikarana Patra, Tarva Patra,Lease cum Sale Agreement, Lease Agreement, Lease,
                            Utility Bill, Pension Certificate, Death Certificate, Salary Slip, Ledger / Balance Sheet, Insurance Policy, KYC Form, Shop Establishment Certificate or any other document.
                            Image may have more than 1 identification document. Response should be
                            only the document type and nothing else. If no document is found return Others"""]
    )
    response = model.generate_content(
        [image1, """What is the identity document type?"""],
        generation_config=generation_config,
        safety_settings=safety_settings,
        stream=False,
    )
    
    labels = []
    labels.append(response.text)
    return labels