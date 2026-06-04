import logging
import re
from typing import Dict, Any, Tuple, List
from cerberus import Validator

logger = logging.getLogger(__name__)

# Default Cerberus schemas for common document types
DEFAULT_SCHEMAS: Dict[str, Dict[str, Any]] = {
    "pan_card": {
        "pan_number": {
            "type": "string",
            "required": True,
            "regex": "^[A-Z]{5}[0-9]{4}[A-Z]{1}$",
            "meta": {"label": "PAN Number", "description": "Permanent Account Number formatted as 5 letters, 4 digits, 1 letter."}
        },
        "full_name": {
            "type": "string",
            "required": True,
            "minlength": 3,
            "meta": {"label": "Full Name", "description": "Legal full name as printed on the card."}
        },
        "dob": {
            "type": "string",
            "required": True,
            "regex": "^(0[1-9]|[12][0-9]|3[01])[-/.](0[1-9]|1[012])[-/.](19|20)\\d\\d$",
            "meta": {"label": "Date of Birth", "description": "Formatted as DD/MM/YYYY or DD-MM-YYYY."}
        }
    },
    "invoice": {
        "invoice_number": {
            "type": "string",
            "required": True,
            "meta": {"label": "Invoice Number", "description": "Unique identifier of the invoice."}
        },
        "invoice_date": {
            "type": "string",
            "required": True,
            "meta": {"label": "Invoice Date", "description": "Date invoice was issued."}
        },
        "total_amount": {
            "type": "float",
            "required": True,
            "min": 0.01,
            "meta": {"label": "Total Amount", "description": "Total invoice charge (must be numeric and > 0)."}
        },
        "vendor_name": {
            "type": "string",
            "required": True,
            "minlength": 2,
            "meta": {"label": "Vendor Name", "description": "Name of the supplier or business."}
        }
    },
    "generic": {
        "document_title": {
            "type": "string",
            "required": False,
            "meta": {"label": "Document Title", "description": "Title extracted from the header."}
        }
    },
    "image_analyzer": {
        "primary_subject": {
            "type": "string",
            "required": True,
            "meta": {"label": "Primary Subject", "description": "The main subject detected in the image."}
        },
        "location": {
            "type": "string",
            "required": True,
            "meta": {"label": "Location / Setting", "description": "The environment or setting of the image."}
        },
        "action_detected": {
            "type": "string",
            "required": True,
            "meta": {"label": "Action Detected", "description": "The action being performed by the primary subject."}
        },
        "scene_description": {
            "type": "string",
            "required": False,
            "meta": {"label": "Scene Description", "description": "Full description of the visual scene."}
        },
        "extracted_text": {
            "type": "string",
            "required": False,
            "meta": {"label": "Extracted Text / Watermark", "description": "Printed text or watermark found on the image."}
        }
    }
}

class CoercingValidator(Validator):
    """
    Custom Cerberus Validator that performs type coercion for float/int/bool
    automatically before validating properties.
    """
    def _validate_type_float(self, value):
        if isinstance(value, float):
            return True
        try:
            float(value)
            return True
        except (ValueError, TypeError):
            return False

def coerce_data(data: Dict[str, Any], schema: Dict[str, Any]) -> Dict[str, Any]:
    """
    Coerces input dictionary values based on schema expected types.
    For example, "150.50" (str) -> 150.50 (float) for a float field.
    """
    coerced = {}
    for key, val in data.items():
        if key in schema:
            expected_type = schema[key].get("type")
            if expected_type == "float" and val is not None and not isinstance(val, float):
                try:
                    # Strip currency symbols and commas before converting, preserve minus sign
                    clean_val = re.sub(r'[^\d.-]', '', str(val))
                    coerced[key] = float(clean_val)
                except ValueError:
                    coerced[key] = val
            elif expected_type == "integer" and val is not None and not isinstance(val, int):
                try:
                    clean_val = re.sub(r'[^\d-]', '', str(val))
                    coerced[key] = int(clean_val)
                except ValueError:
                    coerced[key] = val
            else:
                coerced[key] = val
        else:
            coerced[key] = val
    return coerced

def validate_extraction(doc_type: str, data: Dict[str, Any], custom_schema: Dict[str, Any] = None) -> Tuple[bool, Dict[str, List[str]], Dict[str, Any]]:
    """
    Validates extracted key-value pairs against rules for the specific doc_type.
    Returns:
      - is_valid (bool)
      - errors (dict of field -> list of messages)
      - coerced_data (dict with type-coerced values)
    """
    # Pick schema (custom schema takes precedence over defaults)
    schema = custom_schema if custom_schema is not None else DEFAULT_SCHEMAS.get(doc_type, DEFAULT_SCHEMAS["generic"])
    
    # We only validate fields that are defined in the schema
    # Bounding boxes and confidences are kept separate, this data dictionary should contain just the raw text fields
    clean_data = {}
    for key, field_info in data.items():
        # Extracted data contains dicts: {"value": "...", "confidence": 0.85, "bbox": [...]}
        if isinstance(field_info, dict) and "value" in field_info:
            clean_data[key] = field_info["value"]
        else:
            clean_data[key] = field_info
            
    # Perform type coercion
    coerced_vals = coerce_data(clean_data, schema)
    
    # Instantiate custom validator
    v = CoercingValidator(schema)
    
    is_ok = v.validate(coerced_vals)
    
    errors = {}
    if not is_ok:
        # Standardize error messages
        for field, err_msgs in v.errors.items():
            if isinstance(err_msgs, list):
                errors[field] = [str(m) for m in err_msgs]
            else:
                errors[field] = [str(err_msgs)]
                
    # Update field validations in original dict
    return is_ok, errors, coerced_vals
