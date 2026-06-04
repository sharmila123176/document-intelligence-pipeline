import logging
import os
from datetime import datetime
import uuid
from sqlalchemy import create_engine, Column, String, DateTime, JSON, Integer, Boolean, ForeignKey
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import sessionmaker, relationship
from .config import settings

logger = logging.getLogger(__name__)

# Attempt database engine connection with automatic SQLite local storage fallback
engine = None
try:
    if settings.DATABASE_URL and settings.DATABASE_URL.startswith("postgresql"):
        # Short timeout to fail fast if DB is offline
        engine = create_engine(
            settings.DATABASE_URL,
            connect_args={"connect_timeout": 3}
        )
        # Test connection
        with engine.connect() as conn:
            logger.info("Successfully connected to PostgreSQL database.")
except Exception as e:
    logger.warning(f"Database connection failed: {e}. Falling back to Local SQLite Storage.")
    engine = None

if engine is None:
    # Use shared upload directory for local SQLite database file to share across containers
    db_file_path = os.path.join(settings.UPLOAD_DIR, "doc_intel_local.db")
    engine = create_engine(
        f"sqlite:///{db_file_path}",
        connect_args={"check_same_thread": False}
    )
    logger.info(f"Local SQLite database successfully initialized at: {db_file_path}")

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

Base = declarative_base()

class Document(Base):
    __tablename__ = "documents"
    
    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    filename = Column(String, nullable=False)
    file_path = Column(String, nullable=False)
    status = Column(String, default="ingested", nullable=False)  # ingested, processing, review_required, completed, failed
    doc_type = Column(String, default="generic", nullable=False)  # invoice, pan_card, tax_form, generic
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)
    
    # Extraction results
    raw_text = Column(String, nullable=True)
    extracted_data = Column(JSON, nullable=True)  # List/dict of key-values with confidences and bboxes
    validation_errors = Column(JSON, nullable=True)  # Schema rule violation reports
    pipeline_trace = Column(JSON, nullable=True)  # Telemetry traces of execution phases
    
    # Webhook export status
    webhook_delivery_status = Column(String, default="pending", nullable=False)  # pending, delivered, failed, skipped
    webhook_attempts = Column(Integer, default=0, nullable=False)
    
    # Relationships
    review_logs = relationship("ReviewLog", back_populates="document", cascade="all, delete-orphan")

class ValidationRule(Base):
    __tablename__ = "validation_rules"
    
    id = Column(Integer, primary_key=True, index=True)
    doc_type = Column(String, unique=True, index=True, nullable=False)
    schema_data = Column(JSON, nullable=False)  # Cerberus schema definition
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

class ReviewLog(Base):
    __tablename__ = "review_logs"
    
    id = Column(Integer, primary_key=True, index=True)
    document_id = Column(String, ForeignKey("documents.id", ondelete="CASCADE"), nullable=False)
    reviewer = Column(String, default="human_in_the_loop", nullable=False)
    original_data = Column(JSON, nullable=False)
    updated_data = Column(JSON, nullable=False)
    timestamp = Column(DateTime, default=datetime.utcnow, nullable=False)
    
    document = relationship("Document", back_populates="review_logs")

class WebhookConfig(Base):
    __tablename__ = "webhook_configs"
    
    id = Column(Integer, primary_key=True, index=True)
    url = Column(String, nullable=False)
    secret = Column(String, nullable=True)
    field_mapping = Column(JSON, nullable=True)
    active = Column(Boolean, default=True, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)

class User(Base):
    __tablename__ = "users"
    
    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    username = Column(String, unique=True, index=True, nullable=False)
    hashed_password = Column(String, nullable=False)
    salt = Column(String, nullable=False)
    role = Column(String, default="reviewer", nullable=False)  # reviewer, admin
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    
    sessions = relationship("SessionToken", back_populates="user", cascade="all, delete-orphan")

class SessionToken(Base):
    __tablename__ = "session_tokens"
    
    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    token = Column(String, unique=True, index=True, nullable=False)
    user_id = Column(String, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    expires_at = Column(DateTime, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    
    user = relationship("User", back_populates="sessions")

def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

def init_db():
    Base.metadata.create_all(bind=engine)
    
    # Seed default admin user if database is empty
    db = SessionLocal()
    try:
        user_count = db.query(User).count()
        if user_count == 0:
            import hashlib
            import os
            salt = os.urandom(32).hex()
            password_bytes = "password123".encode("utf-8")
            hashed = hashlib.pbkdf2_hmac("sha256", password_bytes, bytes.fromhex(salt), 100000).hex()
            
            admin_user = User(
                username="admin",
                hashed_password=hashed,
                salt=salt,
                role="admin"
            )
            db.add(admin_user)
            db.commit()
            logger.info("Database successfully seeded with default administrative user: admin / password123")
    except Exception as e:
        logger.error(f"Error seeding default admin user: {e}")
    finally:
        db.close()
