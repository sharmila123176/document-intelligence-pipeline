import hmac
import hashlib
import json
import logging
import time
import requests
from sqlalchemy.orm import Session
from .database import Document, WebhookConfig

logger = logging.getLogger(__name__)

def sign_payload(payload: dict, secret: str) -> str:
    """
    Computes an HMAC SHA256 signature for the payload using the secret key.
    """
    if not secret:
        return ""
    serialized = json.dumps(payload, sort_keys=True)
    signature = hmac.new(
        secret.encode('utf-8'),
        serialized.encode('utf-8'),
        hashlib.sha256
    ).hexdigest()
    return signature

def dispatch_webhooks(db: Session, document: Document) -> bool:
    """
    Sends the extracted structured document data to all active webhook endpoints.
    Uses exponential backoff for retries internally if needed, or delegates to Celery.
    Returns True if at least one dispatch was successful or skipped, False if all active endpoints failed.
    """
    active_webhooks = db.query(WebhookConfig).filter(WebhookConfig.active == True).all()
    
    if not active_webhooks:
        logger.info("No active webhooks configured. Skipping webhook export.")
        document.webhook_delivery_status = "skipped"
        db.commit()
        return True

    success = False
    for webhook in active_webhooks:
        headers = {
            "Content-Type": "application/json",
            "User-Agent": "DocIntelPipeline-Webhook/1.0"
        }
        
        # Apply field mapping specific to this webhook
        mapped_data = {}
        if webhook.field_mapping and document.extracted_data and "fields" in document.extracted_data:
            for k, v in document.extracted_data["fields"].items():
                mapped_key = webhook.field_mapping.get(k, k)
                mapped_data[mapped_key] = v.get("value") if isinstance(v, dict) else v

        # Build payload specific to this webhook
        webhook_payload = {
            "event": "document.processed",
            "document_id": document.id,
            "filename": document.filename,
            "doc_type": document.doc_type,
            "status": document.status,
            "raw_text": document.raw_text,
            "extracted_data": document.extracted_data,
            "mapped_data": mapped_data if mapped_data else None,
            "validation_errors": document.validation_errors,
            "timestamp": int(time.time())
        }

        if webhook.secret:
            signature = sign_payload(webhook_payload, webhook.secret)
            headers["X-DocIntel-Signature"] = signature
            
        max_retries = 3
        backoff_sec = 2
        delivered = False
        
        for attempt in range(1, max_retries + 1):
            try:
                document.webhook_attempts += 1
                db.commit()
                
                logger.info(f"Dispatching webhook to {webhook.url} (Attempt {attempt})")
                response = requests.post(webhook.url, json=webhook_payload, headers=headers, timeout=5)
                
                if response.status_code >= 200 and response.status_code < 300:
                    delivered = True
                    logger.info(f"Webhook successfully delivered to {webhook.url}")
                    break
                else:
                    logger.warning(f"Webhook to {webhook.url} returned status code {response.status_code}")
            except Exception as e:
                logger.error(f"Failed webhook attempt {attempt} to {webhook.url}: {str(e)}")
            
            # Backoff before retrying
            if attempt < max_retries:
                time.sleep(backoff_sec)
                backoff_sec *= 2

        if delivered:
            success = True

    document.webhook_delivery_status = "delivered" if success else "failed"
    db.commit()
    return success
