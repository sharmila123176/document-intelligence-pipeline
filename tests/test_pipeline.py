import os
import unittest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

# Inject test database URL before importing database module
os.environ["DATABASE_URL"] = "sqlite:///./test_doc_intel.db"
os.environ["SIMULATION_MODE"] = "True"

from backend.app.main import app
from backend.app.database import Base, get_db, Document, ValidationRule, User, SessionToken
from backend.app.rules_engine import validate_extraction

# Create Test Database Engine
engine = create_engine("sqlite:///./test_doc_intel.db", connect_args={"check_same_thread": False})
TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

def override_get_db():
    db = TestingSessionLocal()
    try:
        yield db
    finally:
        db.close()

# Override FastAPI dependency
app.dependency_overrides[get_db] = override_get_db

class TestDocumentIntelligencePipeline(unittest.TestCase):
    
    @classmethod
    def setUpClass(cls):
        Base.metadata.create_all(bind=engine)
        cls.client = TestClient(app)
        
    @classmethod
    def tearDownClass(cls):
        Base.metadata.drop_all(bind=engine)
        engine.dispose()
        if os.path.exists("./test_doc_intel.db"):
            os.remove("./test_doc_intel.db")
            
    def setUp(self):
        # Clear tables
        db = TestingSessionLocal()
        db.query(Document).delete()
        db.query(ValidationRule).delete()
        db.query(SessionToken).delete()
        db.query(User).delete()
        db.commit()
        
        # Seed test user
        import hashlib
        import os
        salt = os.urandom(32).hex()
        password_bytes = "testpass".encode("utf-8")
        hashed = hashlib.pbkdf2_hmac("sha256", password_bytes, bytes.fromhex(salt), 100000).hex()
        
        self.test_user = User(
            username="testuser",
            hashed_password=hashed,
            salt=salt,
            role="reviewer"
        )
        db.add(self.test_user)
        db.commit()
        db.refresh(self.test_user)
        db.close()
        
        # Authenticate and save headers
        response = self.client.post("/api/auth/login", json={"username": "testuser", "password": "testpass"})
        self.assertEqual(response.status_code, 200)
        self.token = response.json()["token"]
        self.auth_headers = {"Authorization": f"Bearer {self.token}"}

    def test_root_endpoint(self):
        response = self.client.get("/api/status")
        self.assertEqual(response.status_code, 200)
        self.assertIn("online", response.json()["message"])

    def test_user_registration_and_login(self):
        """
        Validates register and login workflows.
        """
        # Register new user
        reg_payload = {"username": "newreviewer", "password": "securepassword123"}
        response = self.client.post("/api/auth/register", json=reg_payload)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["username"], "newreviewer")
        
        # Attempt login
        login_payload = {"username": "newreviewer", "password": "securepassword123"}
        response = self.client.post("/api/auth/login", json=login_payload)
        self.assertEqual(response.status_code, 200)
        self.assertIn("token", response.json())
        
        # Attempt logout
        token = response.json()["token"]
        response = self.client.post("/api/auth/logout", headers={"Authorization": f"Bearer {token}"})
        self.assertEqual(response.status_code, 200)

    def test_endpoint_rejection_without_token(self):
        """
        Asserts that protected API endpoints return 401 on unauthorized access.
        """
        response = self.client.get("/api/rules")
        self.assertEqual(response.status_code, 401)
        
        response = self.client.get("/api/dashboard/stats")
        self.assertEqual(response.status_code, 401)

    def test_business_rules_validation_success(self):
        """
        Tests Cerberus schema validation on a completely valid invoice dataset.
        """
        invoice_schema = {
            "invoice_number": {"type": "string", "required": True},
            "total_amount": {"type": "float", "required": True, "min": 0.01}
        }
        
        extracted_data = {
            "invoice_number": {"value": "INV-100", "confidence": 0.99},
            "total_amount": {"value": "450.50", "confidence": 0.95}
        }
        
        is_valid, errors, coerced = validate_extraction("invoice", extracted_data, invoice_schema)
        self.assertTrue(is_valid)
        self.assertEqual(errors, {})
        self.assertEqual(coerced["total_amount"], 450.50)

    def test_business_rules_validation_failures(self):
        """
        Tests Cerberus schema validation on an invalid invoice dataset (negative price, wrong type).
        """
        invoice_schema = {
            "invoice_number": {"type": "string", "required": True},
            "total_amount": {"type": "float", "required": True, "min": 0.01}
        }
        
        extracted_data = {
            "invoice_number": {"value": "INV-100", "confidence": 0.99},
            "total_amount": {"value": "-25.00", "confidence": 0.95}  # Out of bounds!
        }
        
        is_valid, errors, coerced = validate_extraction("invoice", extracted_data, invoice_schema)
        self.assertFalse(is_valid)
        self.assertIn("total_amount", errors)
        self.assertEqual(coerced["total_amount"], -25.00)

    def test_dashboard_stats_empty_fallback(self):
        """
        Verifies dashboard stats fall back to beautiful simulated seed data when DB is empty.
        """
        response = self.client.get("/api/dashboard/stats", headers=self.auth_headers)
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["processed_count"], 180) # Check seed fallback count
        self.assertEqual(data["review_queue_depth"], 2)

    def test_rule_crud_operations(self):
        """
        Tests creating custom rules in database and reading them back.
        """
        payload = {
            "doc_type": "custom_receipt",
            "schema_data": {
                "store_name": {"type": "string", "required": True}
            }
        }
        
        response = self.client.post("/api/rules", json=payload, headers=self.auth_headers)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["doc_type"], "custom_receipt")
        
        # Read back
        response = self.client.get("/api/rules", headers=self.auth_headers)
        self.assertEqual(response.status_code, 200)
        rules = response.json()
        doc_types = [r["doc_type"] for r in rules]
        self.assertIn("custom_receipt", doc_types)

    def test_structured_data_export(self):
        """
        Tests exporting extracted document fields as JSON and CSV.
        """
        # Create a mock document in database
        db = TestingSessionLocal()
        doc = Document(
            id="test_export_doc_123",
            filename="invoice_mock.pdf",
            file_path="/tmp/mock.pdf",
            doc_type="invoice",
            status="completed",
            extracted_data={
                "fields": {
                    "invoice_number": {"value": "INV-XYZ", "confidence": 0.99},
                    "total_amount": {"value": "1250.00", "confidence": 0.95}
                }
            }
        )
        db.add(doc)
        db.commit()
        db.close()
        
        # Test JSON Export
        response = self.client.get("/api/documents/test_export_doc_123/export/json", headers=self.auth_headers)
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["filename"], "invoice_mock.pdf")
        self.assertEqual(data["extracted_fields"]["invoice_number"], "INV-XYZ")
        
        # Test CSV Export
        response = self.client.get("/api/documents/test_export_doc_123/export/csv", headers=self.auth_headers)
        self.assertEqual(response.status_code, 200)
        self.assertIn("text/csv", response.headers["content-type"])
        self.assertIn("invoice_number", response.text)
        self.assertIn("INV-XYZ", response.text)

    def test_image_analyzer_validation(self):
        """
        Tests Cerberus schema validation for the new image_analyzer classification.
        """
        from backend.app.rules_engine import DEFAULT_SCHEMAS
        
        extracted_data = {
            "primary_subject": {"value": "Red Fox", "confidence": 0.98},
            "location": {"value": "Green Forest", "confidence": 0.95},
            "action_detected": {"value": "The fox is eating food.", "confidence": 0.97},
            "scene_description": {"value": "A fox is eating in the woods.", "confidence": 0.94}
        }
        
        is_valid, errors, coerced = validate_extraction("image_analyzer", extracted_data, DEFAULT_SCHEMAS["image_analyzer"])
        self.assertTrue(is_valid)
        self.assertEqual(errors, {})
        self.assertEqual(coerced["primary_subject"], "Red Fox")
        self.assertEqual(coerced["action_detected"], "The fox is eating food.")


    def test_webhook_field_mapping(self):
        """
        Tests registering a webhook with field mapping and verifying the mapped payload.
        """
        from backend.app.database import WebhookConfig
        from backend.app.webhooks import sign_payload, dispatch_webhooks
        from unittest.mock import patch, MagicMock
        
        # 1. Create a webhook configuration with a custom field mapping
        db = TestingSessionLocal()
        wh = WebhookConfig(
            url="http://mock-receiver.local/webhook",
            secret="super-secret",
            field_mapping={"full_name": "client_name", "dob": "birthdate"},
            active=True
        )
        db.add(wh)
        
        # 2. Create a mock document with extracted data
        doc = Document(
            id="test_mapping_doc_999",
            filename="user_id.png",
            file_path="/tmp/user_id.png",
            doc_type="pan_card",
            status="completed",
            extracted_data={
                "fields": {
                    "full_name": {"value": "John Doe", "confidence": 0.98},
                    "dob": {"value": "01/01/1990", "confidence": 0.95},
                    "pan_number": {"value": "ABCDE1234F", "confidence": 0.99}
                }
            }
        )
        db.add(doc)
        db.commit()
        
        # Mock requests.post to capture payload sent during dispatch
        mock_response = MagicMock()
        mock_response.status_code = 200
        
        with patch("requests.post", return_value=mock_response) as mock_post:
            success = dispatch_webhooks(db, doc)
            self.assertTrue(success)
            
            # Assert requests.post was called with mapped payload
            mock_post.assert_called_once()
            args, kwargs = mock_post.call_args
            payload = kwargs["json"]
            
            self.assertEqual(payload["event"], "document.processed")
            self.assertEqual(payload["document_id"], "test_mapping_doc_999")
            
            # Check mapped data contains the translated fields
            self.assertIn("mapped_data", payload)
            self.assertEqual(payload["mapped_data"]["client_name"], "John Doe")
            self.assertEqual(payload["mapped_data"]["birthdate"], "01/01/1990")
            # Unmapped fields are passed as-is
            self.assertEqual(payload["mapped_data"]["pan_number"], "ABCDE1234F")
            
        db.delete(wh)
        db.delete(doc)
        db.commit()
        db.close()

    def test_chat_qna_assistant(self):
        """
        Tests the /api/chat Q&A endpoint.
        """
        # Create a mock document in database
        db = TestingSessionLocal()
        doc = Document(
            id="test_chat_doc_123",
            filename="pan_card_test.jpg",
            file_path="/tmp/pan_card_test.jpg",
            doc_type="pan_card",
            status="completed",
            raw_text="Name: RAHUL SHARMA\nDOB: 15/08/1990\nPAN NO: ABCDE1234F",
            extracted_data={
                "fields": {
                    "pan_number": {"value": "ABCDE1234F", "confidence": 0.99},
                    "full_name": {"value": "RAHUL SHARMA", "confidence": 0.95}
                }
            }
        )
        db.add(doc)
        db.commit()
        db.close()
        
        # Test chat API endpoint (authenticated)
        payload = {"query": "RAHUL"}
        response = self.client.post("/api/chat", json=payload, headers=self.auth_headers)
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertIn("response", data)
        self.assertIn("pan_card_test.jpg", data["response"])
        self.assertIn("RAHUL SHARMA", data["response"])
        
        # Test chat API endpoint (unauthenticated)
        response = self.client.post("/api/chat", json=payload)
        self.assertEqual(response.status_code, 401)
        
        # Clean up
        db = TestingSessionLocal()
        db.query(Document).filter(Document.id == "test_chat_doc_123").delete()
        db.commit()
        db.close()

    def test_text_chunking(self):
        """
        Tests the RecursiveCharacterTextSplitter and chunk_document_text utilities.
        """
        from backend.app.rag.chunking import RecursiveCharacterTextSplitter, chunk_document_text

        text = "Hello World. This is a simple document text to verify the chunking behavior. Let's split it up."
        
        # Test basic splitter with small size to force chunking
        splitter = RecursiveCharacterTextSplitter(chunk_size=30, chunk_overlap=5)
        chunks = splitter.split_text(text)
        
        self.assertTrue(len(chunks) > 1)
        for chunk in chunks:
            self.assertTrue(len(chunk) <= 30)
            
        # Verify complete document chunking with metadata offsets
        chunked_docs = chunk_document_text(text, chunk_size=40, chunk_overlap=10)
        self.assertTrue(len(chunked_docs) > 0)
        
        # Reconstruct and ensure we can match segments
        for item in chunked_docs:
            idx = item["chunk_index"]
            chk_text = item["text"]
            start = item["start_char"]
            end = item["end_char"]
            
            self.assertEqual(text[start:end], chk_text)
            self.assertEqual(len(chk_text), end - start)

    def test_text_embeddings(self):
        """
        Tests local fallback embedding generation and cosine similarity calculations.
        """
        from backend.app.rag.embeddings import get_embedding, cosine_similarity

        t1 = "SecureBank account opening form for new users"
        t2 = "This is a document about opening checking accounts with SecureBank"
        t3 = "Completely unrelated text about forest animals and trees"

        v1 = get_embedding(t1, dimensions=128)
        v2 = get_embedding(t2, dimensions=128)
        v3 = get_embedding(t3, dimensions=128)

        self.assertEqual(len(v1), 128)
        self.assertEqual(len(v2), 128)
        self.assertEqual(len(v3), 128)

        # Confirm normalized unit vectors (magnitude ~ 1.0)
        import math
        mag1 = math.sqrt(sum(x * x for x in v1))
        self.assertAlmostEqual(mag1, 1.0, places=4)

        sim_related = cosine_similarity(v1, v2)
        sim_unrelated = cosine_similarity(v1, v3)

        # Semantically related strings (containing overlaps like SecureBank, account, opening) should have higher similarity
        self.assertTrue(sim_related > sim_unrelated)
        self.assertTrue(0.0 <= sim_related <= 1.0)
        self.assertTrue(0.0 <= sim_unrelated <= 1.0)

    def test_vector_store(self):
        """
        Tests document chunk additions, similarity searches, and deletions in SimpleVectorStore.
        """
        from backend.app.rag.vector_store import SimpleVectorStore
        import tempfile
        import os

        # Use temporary file path for the vector store db
        with tempfile.NamedTemporaryFile(suffix=".json", delete=False) as tmp:
            tmp_path = tmp.name

        try:
            store = SimpleVectorStore(storage_path=tmp_path)
            
            # Seed mock data
            doc_id = "test_doc_999"
            chunks = [
                {"chunk_index": 0, "text": "This is the first segment of text.", "start_char": 0, "end_char": 34},
                {"chunk_index": 1, "text": "Second chunk discusses database schemas.", "start_char": 35, "end_char": 75}
            ]
            # Custom mock embeddings with 4 dimensions
            embeddings = [
                [1.0, 0.0, 0.0, 0.0],  # Chunk 0
                [0.0, 1.0, 0.0, 0.0]   # Chunk 1
            ]
            metadata = {"doc_type": "invoice", "filename": "test.pdf"}

            store.add_chunks(doc_id, chunks, embeddings, metadata)

            # Assert addition
            self.assertIn(doc_id, store.records)
            self.assertEqual(len(store.records[doc_id]), 2)
            
            # Verify serialization
            store_loaded = SimpleVectorStore(storage_path=tmp_path)
            self.assertIn(doc_id, store_loaded.records)

            # Run similarity search matching Chunk 1's embedding
            query_emb = [0.0, 1.0, 0.0, 0.0]
            results = store_loaded.similarity_search(query_emb, k=1)
            
            self.assertEqual(len(results), 1)
            self.assertEqual(results[0]["chunk_index"], 1)
            self.assertEqual(results[0]["document_id"], doc_id)
            self.assertEqual(results[0]["metadata"]["filename"], "test.pdf")
            self.assertAlmostEqual(results[0]["similarity"], 1.0, places=4)

            # Verify deletion
            store_loaded.delete_document(doc_id)
            self.assertNotIn(doc_id, store_loaded.records)
        finally:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)
 
if __name__ == "__main__":
    unittest.main()
