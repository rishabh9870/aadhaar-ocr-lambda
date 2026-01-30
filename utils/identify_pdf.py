import os
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from pdf2image import convert_from_path

from utils.label_image import label_image

def process_pdf_page_for_labeling(image_tuple):
    index, image = image_tuple
    _id = str(uuid.uuid4())
    image_path = f"/tmp/temp_{uuid.uuid4()}.png"
    labels = []

    try:
        image.save(image_path)
        temp_labels = label_image(image_path)
        labels.extend(temp_labels)
    except Exception as e:
        print(f"Labeling failed for page {index}: {e}")
    finally:
        if os.path.exists(image_path):
            os.remove(image_path)
    
    return labels


def split_pdf_and_identify(file_path, allow_multiple_pages=False):
    """Splits pdf for identifying"""
    labels_set = set()
    
    images = convert_from_path(file_path)
    
    if not allow_multiple_pages and len(images) > 2:
        labels = ["PageLimitError"]
        return labels
    
    try:
        with ThreadPoolExecutor(max_workers=4) as executor:
            futures = [
                executor.submit(process_pdf_page_for_labeling, (i, img))
                for i, img in enumerate(images)
            ]

            for future in as_completed(futures):
                page_labels = future.result()
                for label in page_labels:
                    if label != "Others":
                        labels_set.add(label)
    except:
        # Optional: remove the original file only if it is a temp file
        # Uncomment only if this is safe in your app
        if os.path.exists(file_path):
            os.remove(file_path)
        pass

    return list(labels_set)