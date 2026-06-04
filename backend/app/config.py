import os
from pydantic_settings import BaseSettings

class Settings(BaseSettings):
    PROJECT_NAME: str = "Document Intelligence Pipeline"
    
    # Database and Redis
    DATABASE_URL: str = os.getenv("DATABASE_URL", "postgresql://postgres:postgres@localhost:5432/doc_intel")
    REDIS_URL: str = os.getenv("REDIS_URL", "redis://localhost:6379/0")
    
    # API Keys
    GROQ_API_KEY: str = os.getenv("GROQ_API_KEY", "")
    GEMINI_API_KEY: str = os.getenv("GEMINI_API_KEY", "")
    OPENAI_API_KEY: str = os.getenv("OPENAI_API_KEY", "")
    
    # Application Folders
    UPLOAD_DIR: str = os.getenv(
        "UPLOAD_DIR", 
        os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "uploads"))
    )
    
    # OCR and Layout Settings
    PADDLEOCR_LANG: str = os.getenv("PADDLEOCR_LANG", "hi")  # Supports English + Hindi
    SIMULATION_MODE: bool = os.getenv("SIMULATION_MODE", "False").lower() in ("true", "1", "yes")
    
    # Priority Processing Settings
    EXPRESS_QUEUE_TYPES: str = os.getenv("EXPRESS_QUEUE_TYPES", "pan_card,invoice")  # Comma separated fast-track types
    
    class Config:
        case_sensitive = True

settings = Settings()

# Ensure uploads directory exists
os.makedirs(settings.UPLOAD_DIR, exist_ok=True)
