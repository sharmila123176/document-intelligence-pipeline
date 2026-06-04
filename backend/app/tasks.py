import logging
from celery import Celery
from sqlalchemy.orm import Session
from .config import settings
from .database import SessionLocal, Document, ValidationRule
from .ocr_engine import analyze_document, disambiguate_field_with_groq
from .rules_engine import validate_extraction
from .webhooks import dispatch_webhooks

logger = logging.getLogger(__name__)

# Initialize Celery
celery_app = Celery("tasks", broker=settings.REDIS_URL, backend=settings.REDIS_URL)

# Configure Celery
celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="UTC",
    enable_utc=True,
    # Configure express and default queues
    task_default_queue="default",
    task_queues={
        "default": {"exchange": "default", "routing_key": "default"},
        "express": {"exchange": "express", "routing_key": "express"},
    }
)

# Dynamically fall back to eager execution if Redis is not running
try:
    import redis
    r = redis.Redis.from_url(settings.REDIS_URL, socket_timeout=1.0)
    r.ping()
    logger.info("Successfully connected to Redis. Celery broker is active.")
except Exception as e:
    logger.warning(f"Redis not available: {e}. Enabling Celery Eager Mode (synchronous processing fallback).")
    celery_app.conf.task_always_eager = True

@celery_app.task(name="app.tasks.process_document_task")
def process_document_task(doc_id: str):
    """
    Orchestrates the asynchronous processing of a document:
    OCR (PaddleOCR) -> Layout (Surya) -> Groq Disambiguation -> Validation (Cerberus) -> Export (Webhook)
    """
    db: Session = SessionLocal()
    try:
        document = db.query(Document).filter(Document.id == doc_id).first()
        if not document:
            logger.error(f"Document with ID {doc_id} not found in database.")
            return

        logger.info(f"Starting async processing for document: {document.filename} (ID: {doc_id})")
        document.status = "processing"
        db.commit()

        # Step 1: Run OCR and Layout Analysis
        extracted_results = analyze_document(document.file_path, document.doc_type)
        
        # Update classification type if it was auto-detected/changed during OCR analysis
        if "doc_type" in extracted_results:
            document.doc_type = extracted_results["doc_type"]
            
        document.raw_text = extracted_results["raw_text"]
        layout_data = extracted_results["layout_data"]
        extracted_data = extracted_results["extracted_data"]
        
        # Trace ocr_layout phase
        from datetime import datetime
        trace = dict(document.pipeline_trace or {})
        trace["ocr_layout"] = datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S")
        document.pipeline_trace = trace
        db.commit()
        
        # Step 2: Disambiguate Low-Confidence or Rule-Violating Fields using Groq Vision API
        rule_db = db.query(ValidationRule).filter(ValidationRule.doc_type == document.doc_type).first()
        custom_schema = rule_db.schema_data if rule_db else None
        
        _, initial_errors, _ = validate_extraction(
            doc_type=document.doc_type,
            data=extracted_data,
            custom_schema=custom_schema
        )
        
        low_confidence_threshold = 0.60
        triggered_groq = False
        
        for field_name, field_info in list(extracted_data.items()):
            conf = field_info.get("confidence", 1.0)
            val = field_info.get("value", "")
            bbox = field_info.get("bbox", [])
            
            failed_rules = initial_errors is not None and field_name in initial_errors
            
            if (conf < low_confidence_threshold or failed_rules) and bbox:
                triggered_groq = True
                logger.info(f"Triggering Groq vision correction for field '{field_name}' (conf: {conf:.2f}, failed_rules: {failed_rules}). Current value: '{val}'")
                
                # Perform Groq correction
                corrected_val = disambiguate_field_with_groq(
                    image_path=document.file_path,
                    bbox=bbox,
                    ocr_value=val,
                    field_name=field_name
                )
                
                if corrected_val != val:
                    # Update field value and elevate confidence
                    field_info["value"] = corrected_val
                    field_info["confidence"] = 0.85  # Elevated confidence after AI review
                    logger.info(f"Corrected field '{field_name}' via Groq Vision: '{val}' -> '{corrected_val}'")
                else:
                    logger.info(f"Groq Vision confirmed OCR value '{val}' for field '{field_name}'")

        if triggered_groq:
            trace = dict(document.pipeline_trace or {})
            trace["groq_disambiguation"] = datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S")
            document.pipeline_trace = trace

        # Save the layout and raw extracted data
        document.extracted_data = {
            "fields": extracted_data,
            "layout": layout_data
        }
        db.commit()

        # Step 3: Final Business Rules Validation (Cerberus)
        is_valid, validation_errors, coerced_vals = validate_extraction(
            doc_type=document.doc_type,
            data=extracted_data,
            custom_schema=custom_schema
        )
        
        # Trace validation phase
        trace = dict(document.pipeline_trace or {})
        trace["validation"] = datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S")
        document.pipeline_trace = trace
        db.commit()
        
        # Penalize confidence scores of fields that failed validation rules
        if validation_errors:
            for field_name, errs in validation_errors.items():
                if field_name in extracted_data:
                    original_conf = extracted_data[field_name].get("confidence", 1.0)
                    penalized_conf = min(0.35, original_conf * 0.4)
                    extracted_data[field_name]["confidence"] = penalized_conf
                    logger.info(f"Penalized confidence for invalid field '{field_name}': {original_conf:.2f} -> {penalized_conf:.2f}")
            
            # Re-save the penalized extraction values
            document.extracted_data = {
                "fields": extracted_data,
                "layout": layout_data
            }
            db.commit()
            
        # Save validation errors if any
        document.validation_errors = validation_errors if not is_valid else None
        
        # Step 4: Route to Review Queue or Complete & Export
        # A document goes to the human review queue if:
        # - Business rules validation failed (is_valid == False)
        # - OR there are STILL low confidence fields (confidence < low_confidence_threshold)
        still_has_low_confidence = any(
            f.get("confidence", 1.0) < low_confidence_threshold 
            for f in extracted_data.values()
        )
        
        if not is_valid or still_has_low_confidence:
            document.status = "review_required"
            logger.info(f"Document {document.filename} (ID: {doc_id}) routed to HUMAN REVIEW QUEUE. Valid={is_valid}, LowConf={still_has_low_confidence}")
        else:
            document.status = "completed"
            logger.info(f"Document {document.filename} (ID: {doc_id}) processing COMPLETED successfully.")
            
            # Step 5: Export structured data to downstream system via Webhooks
            # Webhook is triggered immediately as requested: "webhook notifies on completion"
            dispatch_webhook_async(doc_id)
            
        db.commit()

    except Exception as e:
        logger.error(f"Error in process_document_task for {doc_id}: {str(e)}", exc_info=True)
        if document:
            document.status = "failed"
            document.validation_errors = {"pipeline_error": [str(e)]}
            db.commit()
    finally:
        db.close()

@celery_app.task(name="app.tasks.deliver_webhook_task")
def deliver_webhook_task(doc_id: str):
    """
    Asynchronously delivers the processed document data to registered webhooks.
    """
    db: Session = SessionLocal()
    try:
        document = db.query(Document).filter(Document.id == doc_id).first()
        if not document:
            logger.error(f"Document {doc_id} not found for webhook delivery.")
            return

        logger.info(f"Triggering webhook delivery task for document: {document.filename}")
        dispatch_webhooks(db, document)
        
        # Trace export phase
        from datetime import datetime
        trace = dict(document.pipeline_trace or {})
        trace["export"] = datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S")
        document.pipeline_trace = trace
        db.commit()
    except Exception as e:
        logger.error(f"Error delivering webhook for {doc_id}: {e}")
    finally:
        db.close()

def dispatch_webhook_async(doc_id: str):
    """
    Spawns a background thread to execute deliver_webhook_task if Celery is in eager mode
    to prevent blocking the main FastAPI thread, otherwise uses Celery delay.
    """
    if celery_app.conf.task_always_eager:
        import threading
        thread = threading.Thread(target=deliver_webhook_task, args=(doc_id,))
        thread.daemon = True
        thread.start()
        logger.info(f"Spawned background thread to deliver webhook for document {doc_id} without blocking.")
    else:
        deliver_webhook_task.delay(doc_id)
