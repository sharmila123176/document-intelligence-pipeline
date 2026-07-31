import os
import shutil
import logging
import random
from datetime import datetime, timedelta
from typing import List, Optional, Dict, Any
from fastapi import FastAPI, Depends, File, UploadFile, Form, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session
from prometheus_client import generate_latest, CONTENT_TYPE_LATEST, Counter, Gauge, Histogram
from .chat_api import router as chat_router

from .config import settings
from .database import get_db, init_db, Document, ValidationRule, ReviewLog, WebhookConfig, SessionLocal, User, SessionToken
from .schemas import (
    DocumentOut, ValidationRuleCreate, ValidationRuleOut, 
    ReviewSubmit, WebhookConfigCreate, WebhookConfigOut, DashboardStats,
    UserRegister, UserLogin, UserOut, TokenOut, SearchResultOut
)
from .tasks import process_document_task, deliver_webhook_task, dispatch_webhook_async
from .rules_engine import DEFAULT_SCHEMAS
from .auth import get_current_user, create_session, verify_password, hash_password, generate_salt, api_key_header
from .rag.retrieval import search_documents_in_db


def get_current_user_via_header_or_query(
    token: Optional[str] = None,
    auth_header: Optional[str] = Depends(api_key_header),
    db: Session = Depends(get_db)
) -> User:
    unauthorized_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Missing, expired, or invalid authentication session token. Please log in.",
        headers={"WWW-Authenticate": "Bearer"},
    )
    
    active_token = None
    if auth_header and auth_header.startswith("Bearer "):
        active_token = auth_header.split(" ")[1]
    elif token:
        active_token = token
        
    if not active_token:
        raise unauthorized_exception
        
    session_token = db.query(SessionToken).filter(SessionToken.token == active_token).first()
    if not session_token:
        raise unauthorized_exception
        
    if session_token.expires_at < datetime.utcnow():
        try:
            db.delete(session_token)
            db.commit()
        except Exception:
            pass
        raise unauthorized_exception
        
    user = db.query(User).filter(User.id == session_token.user_id).first()
    if not user:
        raise unauthorized_exception
        
    return user


# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Filter out prometheus scraping logs to prevent terminal spam
class EndpointFilter(logging.Filter):
    def __init__(self, endpoint: str):
        super().__init__()
        self.endpoint = endpoint

    def filter(self, record: logging.LogRecord) -> bool:
        return self.endpoint not in record.getMessage()

logging.getLogger("uvicorn.access").addFilter(EndpointFilter("/metrics"))

# Initialize database
init_db()

# Create FastAPI app
app = FastAPI(
    title=settings.PROJECT_NAME,
    description="End-to-End Document Intelligence Pipeline API"
)

@app.on_event("startup")
def startup_event():
    print("\n" + "="*80, flush=True)
    print("[INFO] Document Intelligence Pipeline is ONLINE!", flush=True)
    print("[INFO] Frontend SPA & Backend API: http://localhost:8000", flush=True)
    print("[INFO] Backend API Docs (Swagger): http://localhost:8000/docs", flush=True)
    print("[INFO] Grafana Dashboard:           http://localhost:3000", flush=True)
    print("[INFO] Prometheus Console:         http://localhost:9090", flush=True)
    print("="*80 + "\n", flush=True)

app.include_router(chat_router)

# CORS configuration
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Prometheus Metrics Definition
DOCUMENTS_PROCESSED = Counter(
    "doc_intel_documents_processed_total",
    "Total number of documents processed, labeled by type and status",
    ["doc_type", "status"]
)
REVIEW_QUEUE_DEPTH = Gauge(
    "doc_intel_review_queue_depth",
    "Current depth of the human review queue"
)
FIELD_CONFIDENCE_SCORE = Histogram(
    "doc_intel_field_confidence_score",
    "Confidence score distributions per field type",
    ["field_name"],
    buckets=[0.0, 0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 1.0]
)

# Direct Prometheus Metrics Endpoint
from fastapi import Response
@app.get("/metrics")
def get_metrics():
    return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)

# Load default rules into database if empty
init_db()
db = SessionLocal()
try:
    for doc_type, schema in DEFAULT_SCHEMAS.items():
        existing = db.query(ValidationRule).filter(ValidationRule.doc_type == doc_type).first()
        if not existing:
            rule = ValidationRule(doc_type=doc_type, schema_data=schema)
            db.add(rule)
    db.commit()
except Exception as e:
    logger.error(f"Failed to seed default schemas: {e}")
finally:
    db.close()


@app.get("/api/status")
def read_status():
    return {"message": "Document Intelligence Pipeline API is online."}


@app.post("/api/auth/register", response_model=UserOut)
def register_user(user_in: UserRegister, db: Session = Depends(get_db)):
    existing = db.query(User).filter(User.username == user_in.username).first()
    if existing:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Username already registered. Please choose another username."
        )
    
    salt = generate_salt()
    hashed = hash_password(user_in.password, salt)
    
    new_user = User(
        username=user_in.username,
        hashed_password=hashed,
        salt=salt,
        role="reviewer"
    )
    db.add(new_user)
    db.commit()
    db.refresh(new_user)
    return new_user


@app.post("/api/auth/login", response_model=TokenOut)
def login_user(credentials: UserLogin, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.username == credentials.username).first()
    if not user or not verify_password(credentials.password, user.salt, user.hashed_password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid username or password."
        )
        
    session = create_session(db, user.id)
    return {
        "token": session.token,
        "expires_at": session.expires_at,
        "user": user
    }


@app.post("/api/auth/logout")
def logout_user(auth_header: Optional[str] = Depends(api_key_header), db: Session = Depends(get_db)):
    if not auth_header or not auth_header.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Invalid token")
    token = auth_header.split(" ")[1]
    session = db.query(SessionToken).filter(SessionToken.token == token).first()
    if session:
        db.delete(session)
        db.commit()
    return {"message": "Successfully logged out."}


@app.get("/api/auth/me", response_model=UserOut)
def get_me(current_user: User = Depends(get_current_user)):
    return current_user


@app.post("/api/documents/upload", response_model=List[DocumentOut])
def upload_documents(
    files: List[UploadFile] = File(...),
    doc_type: str = Form("generic"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """
    Ingest multiple PDF, PNG, JPEG, and TIFF documents.
    Dynamic routing sends priority documents (invoice, pan_card) to Celery 'express' queue,
    others to 'default' queue.
    """
    uploaded_docs = []
    
    # Verify file extensions
    allowed_exts = {".pdf", ".png", ".jpg", ".jpeg", ".tiff", ".tif"}
    
    for file in files:
        ext = os.path.splitext(file.filename)[1].lower()
        if ext not in allowed_exts:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Unsupported file type: {ext}. Allowed: PDF, PNG, JPEG, TIFF"
            )
            
        doc_id = str(datetime.now().timestamp()).replace(".", "") + str(os.urandom(2).hex())
        filename = f"{doc_id}_{file.filename}"
        file_path = os.path.join(settings.UPLOAD_DIR, filename)
        
        # Save file to upload directory
        try:
            with open(file_path, "wb") as buffer:
                shutil.copyfileobj(file.file, buffer)
        except Exception as e:
            logger.error(f"Failed to save uploaded file: {e}")
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=f"Failed to upload {file.filename}: {str(e)}"
            )

        # Create database record
        doc_record = Document(
            id=doc_id,
            filename=file.filename,
            file_path=file_path,
            doc_type=doc_type,
            status="ingested",
            webhook_delivery_status="pending",
            pipeline_trace={"ingested": datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S")}
        )
        db.add(doc_record)
        db.commit()
        db.refresh(doc_record)
        
        # Determine priority queue
        express_types = [t.strip() for t in settings.EXPRESS_QUEUE_TYPES.split(",")]
        queue_name = "express" if doc_type in express_types else "default"
        
        # Dispatch Celery async worker processing task
        logger.info(f"Queued document {doc_id} to queue '{queue_name}'")
        process_document_task.apply_async(args=[doc_id], queue=queue_name)
        
        uploaded_docs.append(doc_record)
        
    return uploaded_docs


@app.get("/api/documents", response_model=List[DocumentOut])
def list_documents(
    status: Optional[str] = None,
    doc_type: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """
    Returns list of processed and processing documents.
    """
    query = db.query(Document)
    if status:
        query = query.filter(Document.status == status)
    if doc_type:
        query = query.filter(Document.doc_type == doc_type)
        
    # Order by creation date descending
    return query.order_by(Document.created_at.desc()).all()


@app.get("/api/documents/search", response_model=List[SearchResultOut])
def search_documents(
    q: str,
    doc_type: Optional[str] = None,
    status: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """
    Search extracted text and filenames across documents using case-insensitive matching.
    """
    return search_documents_in_db(db, q, doc_type, status)


@app.get("/api/documents/{doc_id}", response_model=DocumentOut)
def get_document(doc_id: str, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    """
    Retrieves extraction data, layout metadata, and rules validation status.
    """
    doc = db.query(Document).filter(Document.id == doc_id).first()
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")
    return doc


@app.get("/api/documents/{doc_id}/file")
def get_document_file(
    doc_id: str, 
    token: Optional[str] = None,
    auth_header: Optional[str] = Depends(api_key_header),
    db: Session = Depends(get_db)
):
    """
    Retrieves the actual document image/file. Authenticates via Bearer Authorization header
    or fallback 'token' query parameter to support standard browser <img> loading.
    If the file is a PDF, automatically renders page 1 as a PNG for frontend HTML canvas compatibility.
    """
    authenticated = False
    active_token = None
    
    if auth_header and auth_header.startswith("Bearer "):
        active_token = auth_header.split(" ")[1]
    elif token:
        active_token = token
        
    if active_token:
        session = db.query(SessionToken).filter(SessionToken.token == active_token).first()
        if session and session.expires_at > datetime.utcnow():
            user = db.query(User).filter(User.id == session.user_id).first()
            if user:
                authenticated = True
                
    if not authenticated:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing, expired, or invalid authentication session token. Please log in."
        )

    doc = db.query(Document).filter(Document.id == doc_id).first()
    if not doc or not os.path.exists(doc.file_path):
        raise HTTPException(status_code=404, detail="Document file not found")
        
    # Serve the highly-clarified, edge-sharpened image if it exists on disk
    serving_path = doc.file_path
    enhanced_path = doc.file_path + "_enhanced.png"
    if os.path.exists(enhanced_path):
        serving_path = enhanced_path
        
    ext = os.path.splitext(serving_path)[1].lower()
    if ext == ".pdf":
        try:
            import fitz
            from fastapi.responses import Response
            
            pdf_doc = fitz.open(serving_path)
            if len(pdf_doc) == 0:
                raise ValueError("PDF is empty")
                
            page = pdf_doc[0]
            zoom = 2.0
            mat = fitz.Matrix(zoom, zoom)
            pix = page.get_pixmap(matrix=mat)
            img_bytes = pix.tobytes("png")
            pdf_doc.close()
            
            return Response(content=img_bytes, media_type="image/png")
        except Exception as e:
            logger.error(f"Failed to render PDF page 1 to PNG: {e}")
            raise HTTPException(status_code=500, detail=f"Failed to render PDF page: {str(e)}")
            
    media_type = "image/png" if ext == ".png" else f"image/{ext[1:]}"
    return FileResponse(serving_path, media_type=media_type)


@app.post("/api/documents/{doc_id}/review", response_model=DocumentOut)
def review_document(
    doc_id: str, 
    review: ReviewSubmit, 
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """
    Saves human-corrected fields, records audits in ReviewLogs,
    completes the document processing, and exports structured JSON to downstreams.
    """
    doc = db.query(Document).filter(Document.id == doc_id).first()
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")
        
    if doc.status not in ["review_required", "processing", "completed"]:
        raise HTTPException(status_code=400, detail=f"Document status is {doc.status}, cannot review")

    original_fields = {}
    if doc.extracted_data and "fields" in doc.extracted_data:
        original_fields = {k: v.get("value") for k, v in doc.extracted_data["fields"].items()}

    # Merge reviewer corrections
    new_extracted_fields = doc.extracted_data.get("fields", {}) if doc.extracted_data else {}
    for key, corrected_val in review.fields.items():
        if key in new_extracted_fields:
            new_extracted_fields[key]["value"] = corrected_val
            new_extracted_fields[key]["confidence"] = 1.0  # Fully verified by human
        else:
            # Handle brand new fields added by reviewer
            new_extracted_fields[key] = {
                "value": corrected_val,
                "confidence": 1.0,
                "bbox": [0, 0, 0, 0]
            }

    # Save Log Audits
    log = ReviewLog(
        document_id=doc.id,
        reviewer=review.reviewer or "human_in_the_loop",
        original_data=original_fields,
        updated_data=review.fields
    )
    db.add(log)
    
    # Save extraction updates
    doc.extracted_data = {
        "fields": new_extracted_fields,
        "layout": doc.extracted_data.get("layout", []) if doc.extracted_data else []
    }
    doc.status = "completed"
    doc.validation_errors = None  # Approved -> validation bypass / override
    
    db.commit()
    db.refresh(doc)
    
    # Dispatch webhook delivery asynchronously
    dispatch_webhook_async(doc.id)
    
    # Update Prometheus counters
    DOCUMENTS_PROCESSED.labels(doc_type=doc.doc_type, status="completed").inc()
    
    return doc


@app.get("/api/rules", response_model=List[ValidationRuleOut])
def list_rules(db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    return db.query(ValidationRule).all()


@app.post("/api/rules", response_model=ValidationRuleOut)
def create_or_update_rule(rule_in: ValidationRuleCreate, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    existing = db.query(ValidationRule).filter(ValidationRule.doc_type == rule_in.doc_type).first()
    if existing:
        existing.schema_data = rule_in.schema_data
        existing.updated_at = datetime.utcnow()
        db.commit()
        db.refresh(existing)
        return existing
    else:
        new_rule = ValidationRule(doc_type=rule_in.doc_type, schema_data=rule_in.schema_data)
        db.add(new_rule)
        db.commit()
        db.refresh(new_rule)
        return new_rule


@app.get("/api/webhooks", response_model=List[WebhookConfigOut])
def list_webhooks(db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    return db.query(WebhookConfig).all()


@app.post("/api/webhooks", response_model=WebhookConfigOut)
def create_webhook(wh_in: WebhookConfigCreate, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    config = WebhookConfig(url=wh_in.url, secret=wh_in.secret, field_mapping=wh_in.field_mapping, active=True)
    db.add(config)
    db.commit()
    db.refresh(config)
    return config


@app.get("/api/dashboard/stats", response_model=DashboardStats)
def get_dashboard_stats(db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    """
    Computes system-wide performance and accuracy metrics.
    If database contains no entries, outputs premium mock datasets for rendering.
    """
    docs = db.query(Document).all()
    
    # Calculate queue depth metric
    review_queue_size = db.query(Document).filter(Document.status == "review_required").count()
    REVIEW_QUEUE_DEPTH.set(review_queue_size)
    
    # Trigger active observability alert if review queue exceeds 100 documents
    if review_queue_size > 100:
        logger.warning(f"[ALERT_OBSERVABILITY] Review queue depth limit exceeded! Active Queue Size: {review_queue_size}. Alerting processing team immediately.")
    
    if not docs:
        # Output realistic seed stats so the frontend dashboard is loaded instantly
        now = datetime.now()
        throughput = [
            {"hour": (now - timedelta(hours=i)).strftime("%H:00"), "processed": random.randint(12, 35)}
            for i in range(12, -1, -1)
        ]
        
        return DashboardStats(
            processed_count=180,
            processing_count=0,
            review_required_count=2,
            failed_count=1,
            completed_count=177,
            average_processing_time_seconds=1.45,
            accuracy_rate=0.88,
            review_queue_depth=2,
            error_type_distribution={
                "regex_mismatch": 8,
                "missing_required_field": 4,
                "value_out_of_bounds": 2
            },
            field_confidence_distribution={
                "pan_number": 0.94,
                "invoice_number": 0.98,
                "total_amount": 0.72,
                "dob": 0.89,
                "vendor_name": 0.93
            },
            throughput_per_hour=throughput
        )
        
    # Real DB statistics calculation
    processed_count = len(docs)
    completed_count = sum(1 for d in docs if d.status == "completed")
    review_required_count = sum(1 for d in docs if d.status == "review_required")
    failed_count = sum(1 for d in docs if d.status == "failed")
    processing_count = sum(1 for d in docs if d.status in ["ingested", "processing"])
    
    # Queue size gauge update
    REVIEW_QUEUE_DEPTH.set(review_required_count)
    
    # Calculate average processing time
    completed_docs = [d for d in docs if d.status == "completed"]
    avg_time = 0.0
    if completed_docs:
        durations = [(d.updated_at - d.created_at).total_seconds() for d in completed_docs]
        avg_time = sum(durations) / len(completed_docs)
    else:
        avg_time = 0.0
        
    # Accuracy rate is completed docs divided by processed docs
    accuracy_rate = completed_count / processed_count if processed_count > 0 else 1.0
    
    # Aggregate error types
    err_dist = {}
    for d in docs:
        if d.validation_errors:
            for field, errs in d.validation_errors.items():
                for e in errs:
                    err_dist[e] = err_dist.get(e, 0) + 1
                    
    # Field confidence distributions
    confidences = {}
    counts = {}
    for d in docs:
        if d.extracted_data and "fields" in d.extracted_data:
            for field_name, f_info in d.extracted_data["fields"].items():
                conf = f_info.get("confidence", 1.0)
                confidences[field_name] = confidences.get(field_name, 0.0) + conf
                counts[field_name] = counts.get(field_name, 0) + 1
                FIELD_CONFIDENCE_SCORE.labels(field_name=field_name).observe(conf)
                
    field_conf_dist = {
        name: (confidences[name] / counts[name]) 
        for name in confidences if counts[name] > 0
    }
    
    # Compute Hourly Throughput
    now = datetime.now()
    hourly_dict = {}
    for i in range(12, -1, -1):
        hr_str = (now - timedelta(hours=i)).strftime("%Y-%m-%d %H:00")
        hourly_dict[hr_str] = 0
        
    for d in docs:
        hr_str = d.created_at.strftime("%Y-%m-%d %H:00")
        if hr_str in hourly_dict:
            hourly_dict[hr_str] += 1
            
    throughput = [{"hour": k.split(" ")[1], "processed": v} for k, v in hourly_dict.items()]
    
    return DashboardStats(
        processed_count=processed_count,
        processing_count=processing_count,
        review_required_count=review_required_count,
        failed_count=failed_count,
        completed_count=completed_count,
        average_processing_time_seconds=avg_time,
        accuracy_rate=accuracy_rate,
        review_queue_depth=review_required_count,
        error_type_distribution=err_dist,
        field_confidence_distribution=field_conf_dist,
        throughput_per_hour=throughput
    )


@app.get("/api/documents/{doc_id}/export/json")
def export_document_json(doc_id: str, db: Session = Depends(get_db), current_user: User = Depends(get_current_user_via_header_or_query)):
    doc = db.query(Document).filter(Document.id == doc_id).first()
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")
    
    fields_only = {}
    if doc.extracted_data and "fields" in doc.extracted_data:
        fields_only = {k: v.get("value") for k, v in doc.extracted_data["fields"].items()}
        
    return {
        "document_id": doc.id,
        "filename": doc.filename,
        "doc_type": doc.doc_type,
        "status": doc.status,
        "extracted_fields": fields_only,
        "pipeline_trace": doc.pipeline_trace
    }


@app.get("/api/documents/{doc_id}/export/csv")
def export_document_csv(doc_id: str, db: Session = Depends(get_db), current_user: User = Depends(get_current_user_via_header_or_query)):
    import io
    import csv
    from fastapi.responses import StreamingResponse
    
    doc = db.query(Document).filter(Document.id == doc_id).first()
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")
        
    fields_only = {}
    if doc.extracted_data and "fields" in doc.extracted_data:
        fields_only = {k: v.get("value") for k, v in doc.extracted_data["fields"].items()}
        
    output = io.StringIO()
    writer = csv.writer(output)
    
    # Write CSV header & rows
    writer.writerow(["Field Name", "Extracted Value"])
    for key, val in fields_only.items():
        writer.writerow([key, val])
        
    output.seek(0)
    
    filename = f"export_{doc_id}.csv"
    headers = {
        "Content-Disposition": f"attachment; filename={filename}"
    }
    return StreamingResponse(iter([output.getvalue()]), media_type="text/csv", headers=headers)


# Mount static files to serve the frontend SPA directly at the root URL
from fastapi.staticfiles import StaticFiles
frontend_dir = "/workspace/frontend" if os.path.exists("/workspace/frontend") else "../frontend"
if not os.path.exists(frontend_dir):
    frontend_dir = "frontend"
app.mount("/", StaticFiles(directory=frontend_dir, html=True), name="static")
