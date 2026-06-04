# 📘 DocIntel - Technical Reference Manual & Project Documentation

Welcome to the comprehensive technical documentation for the **Document Intelligence Pipeline (DocIntel)**. This document serves as the absolute architectural, operational, and API reference guide for the entire end-to-end stack.

---

## 🗺️ System Architecture

DocIntel is designed as a distributed, highly performant document extraction and processing pipeline. Below is the master architecture of how data flows, rules are evaluated, operator review is triggered, and metrics are emitted.

```mermaid
graph TD
    A[Scanned PDF / Image / TIFF] --> B[FastAPI Gateway / Ingestion API]
    B --> C{Validation Check}
    C -->|Auto-Pass| D[Secure HMAC Webhook Dispatch]
    C -->|Validation Fail OR Low Confidence| E[Human-in-the-Loop Review Queue]
    E -->|Manual Correction & Signoff| D
    
    subgraph Engine [Document Intelligence Engine]
        B --> F[Image Deblurring & Deskewing]
        F --> G[PaddleOCR - Hindi/English Text extraction]
        G --> H[Surya Layout Analyzer - Tables & Bounding Boxes]
        H --> C
    end
    
    subgraph Data [Data & Storage]
        C -.-> I[(SQLite / PostgreSQL)]
        E -.-> I
        B -.-> Auth[(Users & Session Tokens)]
    end
    
    subgraph Observability [Real-Time Monitoring]
        B -.-> J[Prometheus Metrics]
        J -.-> K[Grafana Analytics Dashboard]
    end
```

---

## ⚙️ Core Modules & Stack Breakdown

### 1. Ingestion Gateway & Preprocessing
* **Technology**: FastAPI (Python 3.10)
* **Ingestion API**: Supports single/batch file upload of PDFs, PNGs, JPEGs, and TIFFs.
* **Filter Filters**: Edge-sharpening deblurring filters and auto-deskewing algorithms using OpenCV/Pillow to optimize scans for text processing models.
* **Task Queues**: Prioritizes invoice and identity files (`EXPRESS_QUEUE_TYPES`) to Celery 'express' queue, others to 'default' queue, both brokered by Redis.

### 2. Bilingual OCR & Semantic Layout Engine
* **Technology**: PaddleOCR & Surya Layout Analyzer (CPU optimized)
* **Bilingual Capability**: Parallel parsing of mixed English and Hindi (Devanagari) characters side-by-side using English/Hindi deep learning models.
* **Layout Segmenter**: Identifies printed words, handwriting sections, signatures, stamps, tables, and borders, mapping precise relative bounding boxes (`[x_min, y_min, x_max, y_max]`).

### 3. Declarative Schema Validation Rules
* **Technology**: Cerberus
* **Schema Definition**: JSON-based schema validation definitions (e.g. validating total price is float, PAN format fits regex, store name is present).
* **Validation Outcome**: Documents failing business validation rules or falling below 60% confidence are automatically routed to the Human Review queue.

### 4. Human-in-the-Loop (HITL) Interactive Canvas
* **Technology**: HTML5 Canvas, Vanilla CSS3 (curated dark-mode theme), Custom JavaScript
* **Overlay Mapping**: Renders scanned document images on a dynamic canvas. Bounding-boxes map exactly to coordinates. Hovering on any extracted metadata text field on the right dynamically highlights its corresponding coordinate on the image on the left.
* **Audit Logs**: Commits corrections to `review_logs` table identifying the human operator and original values.

---

## 🔒 Security & Session Authentication System

The project features a highly secure, zero-dependency token-based session authentication system.

```mermaid
sequenceDiagram
    participant User as Web Browser (Frontend)
    participant API as FastAPI Backend (api-gateway)
    participant DB as SQLite / PostgreSQL Database
    
    User->>API: POST /api/auth/register (Credentials)
    API->>DB: Check availability & Store Hashed Password (PBKDF2 + Salt)
    API-->>User: HTTP 200 (Success)
    
    User->>API: POST /api/auth/login (Username & Password)
    API->>DB: Retrieve Salt & Validate Hash
    API->>DB: Create & Store Cryptographic Session Token
    API-->>User: HTTP 200 (Bearer Session Token)
    
    User->>API: Request protected resource (Header Authorization: Bearer <token>)
    API->>DB: Verify active token & expiration
    API-->>User: Protected Data
```

### 1. Cryptographic Password Hashing
To avoid complex binary compilation dependencies on different hosts (e.g. `bcrypt`, `cryptography`), the project leverages Python's built-in `hashlib.pbkdf2_hmac` with dynamic salting:
* **Algorithm**: PBKDF2
* **Hash function**: SHA-256
* **Key Derivation Iterations**: 100,000
* **Unique Salt**: Cryptographically secure 32-byte hexadecimal salt generated per user using `os.urandom(32)`.

### 2. Session Management
Tokens are cryptographically secure 32-byte hex strings generated from random entropy and mapped in the database `session_tokens` table.
* **Expirations**: Configured for 7 days.
* **Revocations**: Logging out deletes the session token instantly from the backend, invalidating subsequent requests.

### 3. Global Client-Side Interceptor
All HTTP requests on the frontend are routed through an overridden `window.fetch` interceptor in `frontend/app.js`:
* Automatically injects `Authorization: Bearer <token>` into the header of every API call.
* Monitors responses globally; if an endpoint returns `401 Unauthorized` (indicating the session has expired or is invalid), it purges stored tokens, breaks analytics polling loops, and smoothly transitions the UI to the login card showing a warning notification.

---

## 🔌 Smart Offline Fallback Mode

If the backend server goes down, DocIntel does not crash. It automatically switches to **Offline Mode**:
* **Connection Sensing**: Active connection health checkers monitor `GET /api/status`. If unreachable, the client switches to `isOfflineMode = true` and shows a warning badge.
* **Offline Authentication**: Features a user store in LocalStorage. Registration and login check credentials against local offline accounts, allowing full entry into the portal and maintaining operations using local browser database seeds!
* **Synchronization Recovery**: Once connection is recovered, it dynamically resumes contact with the server APIs.

---

## 📊 Database Models (Entity-Relationship)

### `User` Table
Tracks registered reviewers and system administrators.
* `id` (String, PK, UUID)
* `username` (String, Unique, Indexed)
* `hashed_password` (String)
* `salt` (String)
* `role` (String, default "reviewer")
* `created_at` (DateTime)

### `SessionToken` Table
Manages active, revocable sessions.
* `id` (String, PK, UUID)
* `token` (String, Unique, Indexed)
* `user_id` (String, FK to Users)
* `expires_at` (DateTime)
* `created_at` (DateTime)

### `Document` Table
Stores raw text extraction, layout coordinate metadata, validation status, and pipeline traces.
* `id` (String, PK)
* `filename` (String)
* `file_path` (String)
* `status` (String: ingested, processing, review_required, completed, failed)
* `doc_type` (String: invoice, pan_card, tax_form, generic)
* `created_at` (DateTime)
* `updated_at` (DateTime)
* `raw_text` (String, nullable)
* `extracted_data` (JSON, key-values, confidences, coordinates)
* `validation_errors` (JSON, rules violation list)
* `pipeline_trace` (JSON, pipeline telemetry times)
* `webhook_delivery_status` (String: pending, delivered, failed)
* `webhook_attempts` (Integer)

---

## 📈 Observability & Prometheus Metrics

DocIntel features native Prometheus endpoints exposing standard telemetry metrics under `/metrics`:
1. `doc_intel_documents_processed_total` (Counter): Cumulative count of processed documents labeled by `doc_type` and final processing `status`.
2. `doc_intel_review_queue_depth` (Gauge): Current count of documents awaiting human review. Triggering active telemetry logs if depth exceeds 100 queue items.
3. `doc_intel_field_confidence_score` (Histogram): Statistical distribution of confidence scores per field type (`field_name`) to detect low confidence models.

---

## 🔌 API Endpoint Reference

### Authentication Endpoints (Unprotected)
* `POST /api/auth/register`: Create a new operator account.
  * *Request Body*: `{"username": "name", "password": "password"}`
  * *Response*: `{"id": "uuid", "username": "name", "role": "reviewer", "created_at": "date"}`
* `POST /api/auth/login`: Validate credentials and issue Bearer token.
  * *Request Body*: `{"username": "name", "password": "password"}`
  * *Response*: `{"token": "hexstring", "expires_at": "date", "user": {"id": "uuid", "username": "name", ...}}`
* `POST /api/auth/logout`: Revoke active session token.
  * *Headers*: `Authorization: Bearer <token>`
* `GET /api/auth/me`: Get profile of currently logged-in user.
  * *Headers*: `Authorization: Bearer <token>`

### Core Document Endpoints (Protected - Bearer Token Required)
* `POST /api/documents/upload`: Upload scanned PDFs or images to start the pipeline.
  * *Form Data*: `files: UploadFile[]`, `doc_type: str`
* `GET /api/documents`: List processed and processing documents.
  * *Query Params*: `status` (optional), `doc_type` (optional)
* `GET /api/documents/{doc_id}`: Retrieve detailed coordinates and Cerberus rule validation report.
* `GET /api/documents/{doc_id}/file`: Serves corrected images or renders page 1 of PDFs to PNG for HTML canvas overlays.
* `POST /api/documents/{doc_id}/review`: Commits corrected metadata values and transitions status to `completed`.
  * *Request Body*: `{"fields": {"field_name": "new_val"}, "reviewer": "name"}`

### Business Rules & Webhooks (Protected - Bearer Token Required)
* `GET /api/rules`: Get validation rules schemas.
* `POST /api/rules`: Create or update custom validation rule schemas.
* `GET /api/webhooks`: Get configured webhook callback endpoints.
* `POST /api/webhooks`: Register a downstream consumer endpoint.
* `GET /api/dashboard/stats`: Retrieve live pipeline performance averages, accuracies, error type spreads, and confidence statistics.
