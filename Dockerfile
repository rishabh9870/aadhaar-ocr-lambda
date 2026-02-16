FROM public.ecr.aws/lambda/python:3.10

# System dependencies
RUN yum update -y && \
    yum install -y poppler-utils \
                   tesseract-ocr \
                   tesseract-langpack-hin \
                   gcc gcc-c++ make \
                   libjpeg-turbo-devel \
                   zlib-devel \
                   freetype-devel && \
    yum clean all

# Copy requirements
COPY requirements.txt .

# Install Python deps normally
RUN pip install --upgrade pip && \
    pip install -r requirements.txt

# Copy app code LAST (after requirements to leverage Docker cache)
COPY lambda_handler.py ${LAMBDA_TASK_ROOT}/
COPY apis/ ${LAMBDA_TASK_ROOT}/apis/
COPY utils/ ${LAMBDA_TASK_ROOT}/utils/
COPY google-creds.json ${LAMBDA_TASK_ROOT}/google-creds.json

# Set environment variable for Google Cloud credentials
ENV GOOGLE_APPLICATION_CREDENTIALS=${LAMBDA_TASK_ROOT}/google-creds.json

CMD ["lambda_handler.lambda_handler"]