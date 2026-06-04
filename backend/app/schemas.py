from datetime import datetime
from typing import Dict, Any, List, Optional
from pydantic import BaseModel

class WebhookConfigBase(BaseModel):
    url: str
    secret: Optional[str] = None
    field_mapping: Optional[Dict[str, str]] = None

class WebhookConfigCreate(WebhookConfigBase):
    pass

class WebhookConfigOut(WebhookConfigBase):
    id: int
    active: bool
    created_at: datetime

    class Config:
        from_attributes = True

class ValidationRuleCreate(BaseModel):
    doc_type: str
    schema_data: Dict[str, Any]

class ValidationRuleOut(BaseModel):
    id: int
    doc_type: str
    schema_data: Dict[str, Any]
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True

class ReviewSubmit(BaseModel):
    fields: Dict[str, Any]  # Key-value pairs submitted by reviewer: { "pan_number": "ABCDE1234F" }
    reviewer: Optional[str] = "human_in_the_loop"

class DocumentOut(BaseModel):
    id: str
    filename: str
    file_path: str
    status: str
    doc_type: str
    created_at: datetime
    updated_at: datetime
    raw_text: Optional[str] = None
    extracted_data: Optional[Dict[str, Any]] = None
    validation_errors: Optional[Dict[str, List[str]]] = None
    webhook_delivery_status: str
    webhook_attempts: int

    class Config:
        from_attributes = True

class DashboardStats(BaseModel):
    processed_count: int
    processing_count: int
    review_required_count: int
    failed_count: int
    completed_count: int
    average_processing_time_seconds: float
    accuracy_rate: float
    review_queue_depth: int
    error_type_distribution: Dict[str, int]
    field_confidence_distribution: Dict[str, float]
    throughput_per_hour: List[Dict[str, Any]]

# User Authentication Schemas
class UserRegister(BaseModel):
    username: str
    password: str

class UserLogin(BaseModel):
    username: str
    password: str

class UserOut(BaseModel):
    id: str
    username: str
    role: str
    created_at: datetime

    class Config:
        from_attributes = True

class TokenOut(BaseModel):
    token: str
    expires_at: datetime
    user: UserOut

    class Config:
        from_attributes = True


class SearchResultOut(BaseModel):
    id: str
    filename: str
    file_path: str
    status: str
    doc_type: str
    created_at: datetime
    updated_at: datetime
    raw_text: Optional[str] = None
    extracted_data: Optional[Dict[str, Any]] = None
    validation_errors: Optional[Dict[str, List[str]]] = None
    snippet: str

    class Config:
        from_attributes = True
