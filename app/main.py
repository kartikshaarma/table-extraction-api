# app/main.py
import os
import uuid
import json
from flask import Flask, request, jsonify, url_for
from flask_cors import CORS
from werkzeug.utils import secure_filename
from celery import Celery
import excel_converter
import logging
import subprocess
import marker_converter  # For non-Maruti PDFs

# Import the new Camelot processor for Maruti files
from processors import camelot_maruti_processor

# (The make_celery function, Flask app setup, etc., remains the same as your working version)
def make_celery(app):
    broker = os.environ.get('CELERY_BROKER_URL', 'redis://redis:6379/0')
    backend = os.environ.get('CELERY_RESULT_BACKEND', 'redis://redis:6379/0')
    
    celery = Celery(app.import_name, broker=broker, backend=backend)
    
    celery.conf.update(
        task_time_limit=10000, task_soft_time_limit=10000,
        worker_concurrency=1, task_acks_late=True, worker_prefetch_multiplier=1
    )
    
    class ContextTask(celery.Task):
        def __call__(self, *args, **kwargs):
            with app.app_context():
                return self.run(*args, **kwargs)
    
    celery.Task = ContextTask
    return celery

logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(name)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

app = Flask(__name__)
CORS(app)

UPLOAD_FOLDER = '/tmp/uploads'
os.makedirs(UPLOAD_FOLDER, exist_ok=True)
ALLOWED_EXTENSIONS = {'pdf', 'xlsx'}
app.config['UPLOAD_FOLDER'] = UPLOAD_FOLDER
app.config['MAX_CONTENT_LENGTH'] = 32 * 1024 * 1024

celery = make_celery(app)

def allowed_file(filename):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS

@app.route('/health', methods=['GET'])
def health_check():
    try:
        redis_ping = celery.backend.client.ping()
        redis_status = "connected" if redis_ping else "disconnected"
    except Exception as e:
        redis_status = f"error: {str(e)}"
    return jsonify({"status": "healthy", "redis": redis_status})

@app.route('/api/extract-tables', methods=['POST'])
def extract_tables():
    if 'file' not in request.files:
        return jsonify({"state": "ERROR", "message": "No file part"}), 400
    file = request.files['file']
    if file.filename == '':
        return jsonify({"state": "ERROR", "message": "No selected file"}), 400
    if not allowed_file(file.filename):
        return jsonify({"state": "ERROR", "message": f"Unsupported file format. Allowed formats: {', '.join(ALLOWED_EXTENSIONS)}"}), 400
    
    company_name = request.form.get('company_name')
    # NEW: document_type param (estimate|bill) - default to estimate for backward compatibility
    document_type = request.form.get('document_type', 'estimate').strip().lower()
    if document_type not in ('estimate', 'bill'):
        return jsonify({"state": "ERROR", "message": "Invalid document_type. Allowed: estimate, bill"}), 400

    logger.info(f"Company name: {company_name}, document_type: {document_type}")

    job_id = str(uuid.uuid4())
    job_dir = os.path.join(app.config['UPLOAD_FOLDER'], job_id)
    os.makedirs(job_dir, exist_ok=True)
    
    filename = secure_filename(file.filename)
    file_path = os.path.join(job_dir, filename)
    file.save(file_path)
    
    file_extension = filename.rsplit('.', 1)[1].lower()
    
    if file_extension in ['xlsx', 'xls']:
        task = process_file.apply_async(args=[job_id, file_path, 'excel', None, None], task_id=job_id)
    elif file_extension == 'pdf':
        # Pass document_type to the task
        task = process_file.apply_async(args=[job_id, file_path, 'pdf', company_name, document_type], task_id=job_id)
    
    job_url = url_for('get_job_status', job_id=job_id, _external=True)
    
    return jsonify({
        "state": "PROCESSING",
        "message": "File uploaded successfully and processing has begun",
        "job_id": job_id,
        "status_url": job_url
    })

@app.route('/api/job-status/<job_id>', methods=['GET'])
def get_job_status(job_id):
    task = process_file.AsyncResult(job_id)
    if task.state == 'PENDING':
        return jsonify({"state": "PROCESSING", "message": "Job is still processing", "job_id": job_id})
    elif task.state == 'SUCCESS':
        return jsonify(task.result)
    elif task.state == 'FAILURE':
        return jsonify({"state": "ERROR", "message": str(task.result)}), 500
    else:
        return jsonify({"state": task.state, "message": "Unexpected state", "job_id": job_id})


@celery.task(bind=True, name='process_file')
def process_file(self, job_id, file_path, file_type, company_name, document_type):
    try:
        logger.info(f"Processing {file_type} file for company '{company_name}' (type={document_type}): {file_path}")
        
        if file_type == 'excel':
            result = excel_converter.excel_to_json_format(file_path)
        
        elif file_type == 'pdf':
            if not company_name:
                raise ValueError("Company name is required for PDF processing")

            # --- ROUTING LOGIC: Use Camelot for Maruti, Marker for others ---
            # For maruti we keep existing Camelot behaviour for both estimate and bill (adjust later if needed)
            if company_name.lower() == 'maruti authorised dealer':
                logger.info("Maruti company detected. Using Camelot processor.")
                result = camelot_maruti_processor.run(file_path)
            
            else: # Use Marker for all other PDF companies
                logger.info(f"'{company_name}' company detected. Using Marker processor.")
                job_dir = os.path.dirname(file_path)
                marker_output_dir = os.path.join(job_dir, "marker_output")
                os.makedirs(marker_output_dir, exist_ok=True)
                
                # Execute marker as before
                command = ["marker_single", file_path, "--output_dir", marker_output_dir, "--output_format", "json"]
                logger.info(f"Running command: {' '.join(command)}")
                
                process = subprocess.run(command, capture_output=True, text=True, check=True, timeout=10000)

                logger.info(f"Command stdout: {process.stdout}")
                if process.stderr: logger.error(f"Command stderr: {process.stderr}")

                pdf_filename_no_ext = os.path.splitext(os.path.basename(file_path))[0]
                marker_output_path = os.path.join(marker_output_dir, pdf_filename_no_ext, f"{pdf_filename_no_ext}.json")
                
                if not os.path.exists(marker_output_path):
                    marker_output_path = os.path.join(marker_output_dir, f"{pdf_filename_no_ext}.json")
                    if not os.path.exists(marker_output_path):
                         raise Exception("Marker did not generate a usable JSON output file.")

                logger.info(f"Using marker output file: {marker_output_path}")

                if company_name.lower() == 'test':
                    with open(marker_output_path, 'r', encoding='utf-8') as f:
                        marker_json_content = json.load(f)
                    result = { "state": "SUCCESS", "result": marker_json_content }
                else:
                    # PASS document_type to marker_converter
                    result = marker_converter.main(marker_output_path, company_name, document_type)
        else:
            raise ValueError(f"Unsupported file type: {file_type}")
        
        logger.info(f"Processing complete for job {job_id}.")
        return result
        
    except Exception as e:
        logger.exception(f"An error occurred during {file_type} processing for job {job_id}")
        cleanup_job_files(job_id)
        raise Exception(f"{file_type.capitalize()} processing failed: {str(e)}")
    finally:
        cleanup_job_files(job_id)

def cleanup_job_files(job_id):
    job_dir = os.path.join(app.config['UPLOAD_FOLDER'], job_id)
    if os.path.exists(job_dir):                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       
        import shutil
        shutil.rmtree(job_dir, ignore_errors=True)

if __name__ == '__main__':
    # Check if SSL certificates exist
    if os.path.exists('ssl/cert.pem') and os.path.exists('ssl/key.pem'):
        print("Starting HTTPS server on port 5443...")
        context = ('ssl/cert.pem', 'ssl/key.pem')
        app.run(host='0.0.0.0', port=5443, ssl_context=context)
    else:
        print("ERROR: SSL certificates not found!")
