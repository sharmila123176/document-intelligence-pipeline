# 📄 Document Intelligence Pipeline (Project 14)
An advanced, production-grade document intelligence pipeline that ingests complex documents (PDFs, images, TIFFs), performs intelligent preprocessing/deblurring, extracts structured text and layout bounding boxes using a bilingual layout engine, applies custom validation rules schemas, routes low-confidence files to a visual human-in-the-loop review queue, and dispatches authenticated webhook events.

Designed to operate seamlessly on resource-constrained systems, the pipeline features a **Zero-Setup High-Fidelity Local Simulation Mode** alongside standard **GPU-Free CPU Deep Learning** and fully containerized Docker services.

---

##  Key Features

* **Ingestion Gateway**: Robust REST APIs supporting multi-format ingestion (PDF, PNG, JPEG, TIFF).
* **Bilingual Layout & Text OCR**: Custom CPU-optimized OCR engines capable of parsing mixed English and Devanagari (Hindi) scripts side-by-side.
* **Layout Analysis**: Semantic layout segmentation with accurate bounding-box alignment for printed text, tables, handwritten forms, stamps, and signatures.
* **Declarative Schema Validation**: Dynamic runtime validation of extracted data structures against configurable schemas using `Cerberus`.
* **Human-in-the-Loop (HITL) Queue**: Visual review dashboard enabling operators to inspect low-confidence or validation-failed extractions and make side-by-side point-and-click corrections.
* **Secure Webhooks**: Asynchronous dispatch of processed, validated documents with `HMAC-SHA256` signatures to secure consumer callbacks.
* **Premium Glassmorphic Analytics Dashboard**: Interactive single-page app displaying real-time metrics, throughput, error categories, database state, and rule analytics.

---

## System Architecture

 
```
                           USER

                             │
                             ▼
                  Upload PDF / Image / TIFF
                             │
                             ▼
                  FastAPI Ingestion API
                             │
                             ▼
               Image Preprocessing (OpenCV)
      (Deblur • Deskew • Denoise • Threshold)
                             │
                             ▼
            PaddleOCR (English + Hindi OCR)
                             │
                             ▼
             Surya Layout Analysis Engine
      (Tables • Paragraphs • Bounding Boxes)
                             │
                             ▼
                 Schema Validation (Cerberus)
                             │
              ┌──────────────┴──────────────┐
              │                             │
              ▼                             ▼
      Validation Passed            Validation Failed
              │                             │
              ▼                             ▼
      Store Results in DB          Human Review Queue
              │                             │
              └──────────────┬──────────────┘
                             ▼
                  Reviewer Approval
                             │
                             ▼
             Secure HMAC Webhook Dispatch
                             │
                             ▼
                  External Business System

────────────────────────────────────────────────────────────

            Monitoring & Observability

         Prometheus ─────────► Grafana Dashboard
                       ▲
                       │
           FastAPI + OCR + Database Metrics

---


## 📂 Project Directory Structure

```text
document-intelligence-pipeline/
├── backend/                       # FastAPI Backend Application
│   ├── app/                       # Core backend application modules
│   │   ├── rag/                   # RAG (Retrieval-Augmented Generation) engine files
│   │   │   ├── chunking.py        # Text chunking algorithms
│   │   │   ├── embeddings.py      # Vector embeddings generator
│   │   │   ├── retrieval.py       # Context search & retrieval logic
│   │   │   └── vector_store.py    # Vector database store interface
│   │   ├── auth.py                # Reviewer login, JWT verification & registration
│   │   ├── chat_api.py            # AI assistant Q&A conversational router
│   │   ├── config.py              # Application environment configurations
│   │   ├── database.py            # SQLAlchemy database models and initialization
│   │   ├── main.py                # FastAPI main entrypoint and endpoint routes
│   │   ├── ocr_engine.py          # Preprocessing, Bilingual OCR & Layout extraction
│   │   ├── rules_engine.py        # Declarative schema rules validator (Cerberus)
│   │   ├── schemas.py             # Pydantic schemas/request-response serializers
│   │   ├── tasks.py               # Celery asynchronous worker tasks
│   │   └── webhooks.py            # Webhook dispatch utility with HMAC signature
│   ├── Dockerfile                 # Docker container instructions for backend/worker
│   └── requirements.txt           # Python dependency file
├── frontend/                      # SPA UI Application (Glassmorphic Interface)
│   ├── app.js                     # Core frontend SPA interaction logic
│   ├── index.html                 # Main interface markup file
│   └── style.css                  # Custom styling (glassmorphic theme & layout)
├── grafana/                       # Grafana dashboard configs
│   ├── dashboards/                # JSON dashboard schemas
│   └── provisioning/              # Datasource & dashboard provisioning
├── k8s/                           # Kubernetes Deployment Manifests
│   ├── backend-deployment.yaml    # Deployment config for FastAPI app
│   ├── celery-workers-deployment.yaml # Deployment for celery task runner
│   ├── hpa-celery-workers.yaml    # Horizontal Pod Autoscaling configurations
│   ├── postgres-deployment.yaml   # Postgres database container definition
│   └── redis-deployment.yaml      # Redis queue container definition
├── terraform/                     # IaC Provisioning Scripts
│   ├── main.tf                    # Main infra components
│   ├── outputs.tf                 # Output state parameters
│   └── variables.tf               # Terraform parameter definitions
├── tests/                         # Automated test suite
│   └── test_pipeline.py           # Integration test suite for processing & webhooks
├── prometheus.yml                 # Prometheus target metrics config
├── docker-compose.yml             # Orchestrates full containerized production stack
├── .env                           # Configured environment variables (ignored in Git)
└── README.md                      # Main system documentation & setup guide
```

---
## Step by Step process

## Step 1: Document Ingestion (API Gateway)
What happens: The user uploads a file (PDF, PNG, JPG) to the FastAPI backend gateway (main.py).
Routing: Depending on the file type (e.g., identity card vs. standard report), it gets classified and sent to either an express queue or a default queue managed by Celery & Redis (tasks.py).

## Step 2: Preprocessing & OCR
Preprocessing: The image is cleaned using OpenCV (deblurring, deskewing) to sharpen text for AI model accuracy.
Extraction: The system runs bilingual OCR via PaddleOCR (ocr_engine.py) to extract English and Hindi characters side-by-side.
Layout Mapping: A Layout Segmenter (Surya Layout Analyzer) identifies structural elements like tables, borders, and paragraphs, assigning coordinate bounding boxes to them.

## Step 3: Rules & Validation Evaluation
What happens: Extracted data goes through the rules_engine.py to check for business rules (e.g., regex matching on Tax/PAN ID formats, total prices parsing to valid numbers).
Confidence Check: If the validation rules fail, or if the AI model extraction confidence falls below 60%, the file is flagged for manual review.

## Step 4: Human-in-the-Loop (HITL) Canvas Review
What happens: Flagged documents are loaded in the interactive frontend dashboard (index.htmland app.js).
Interaction: An operator views the scanned file rendered on an HTML5 canvas alongside the extracted fields. Clicking or hovering over any extracted field instantly highlights its coordinates on the original image, allowing the operator to correct discrepancies.

## Step 5: Webhook Dispatch & Storage
Data Storage: Data is stored in the database (database.py).
Secure Delivery: Once finalized (either automatically or via human review), the data is packaged and dispatched to downstream client systems via webhooks with secure HMAC-SHA256 signatures (webhooks.py) to ensure data integrity.

## Step 6: Real-Time Monitoring
Metrics: Prometheus scrapes system health and processing metrics.
Visuals: Grafana visualizes statistics like error rates, processing latency, and operator review counts on a dashboard.


---

## Quick Start & Launch Guide

Depending on your local system's resources, you can launch the pipeline using either **Local Quickstart Mode** (fast, zero-overhead SQLite, Celery in-process) or **Docker Compose Mode** (full production stack with Celery workers, Redis, PostgreSQL, Prometheus, and Grafana).

### Option A: Local Quickstart Mode (Recommended for Demos)
Ideal for quick presentations, system resource conservation, or environments with restricted disk space.

1. **Open PowerShell/Terminal** and navigate to the project directory:
   ```bash
   cd c:\Users\sharmila\OneDrive\Desktop\document-intelligence-pipeline
   ```

2. **Activate the Virtual Environment**:
   * **PowerShell (Windows)**:
     ```powershell
     .\venv\Scripts\Activate.ps1
     ```
   * **Command Prompt (Windows)**:
     ```cmd
     venv\Scripts\activate.bat
     ```
   * **Bash (Linux/Mac)**:
     ```bash
     source venv/bin/activate
     ```

3. **Navigate to the Backend Directory**:
   ```bash
   cd backend
   ```

4. **Launch the FastAPI Server**:
   Run the application with simulation mode enabled:
   ```powershell
   $env:SIMULATION_MODE="True"
   python -m uvicorn app.main:app --port 8000 --host 127.0.0.1 --reload
   ```

5. **Access the Application**:
   * Open your web browser and go to: **[http://localhost:8000](http://localhost:8000)**

---

### Option B: Docker Compose Mode (Containerized Production Stack)
Ensure Docker Desktop is running on your machine and has sufficient disk space (> 5 GB).

1. Run the following command from the root directory:
   ```bash
   docker-compose up --build
   ```

2. Once spun up, the following services are available:
   * **SPA Frontend & FastAPI Server**: [http://localhost:8000](http://localhost:8000)
   * **Prometheus Metrics**: [http://localhost:9090](http://localhost:9090)
   * **Grafana Dashboard**: [http://localhost:3000](http://localhost:3000) (Username: `admin`, Password: `admin`)
   * **PostgreSQL Database**: `localhost:5432`
   * **Redis Queue Broker**: `localhost:6379`

---

## 🎤 Step-by-Step HR Presentation Script

This checklist guarantees a flawless live demonstration of your pipeline in front of your HR Manager or technical evaluators.

### **Phase 1: Setup & Splash Impression**
1. **Launch the Server**: Use **Option A (Local Quickstart)** for instant boot-up.
2. **Open the App**: Navigate to `http://localhost:8000` in Google Chrome or Edge.
3. **Pitch the UI**: Highlight the high-fidelity **glassmorphic design language**, curated dark-mode theme, smooth micro-animations, and visual cards. Show them the real-time statistics dashboard displaying *System Status*, *Extracted Tables Count*, *Throughput*, and *Confidence Analytics*.

### **Phase 2: Live Ingestion & AI Processing**
1. Click on the **"Ingestion Gateway"** tab or scroll to the upload section.
2. Select any document image or the sample bank form.
3. Toggle the **Simulation Mode** (enabled by default) to illustrate the exact parsing of a complex, skewed, and low-contrast **SecureBank Account Opening Form**.
4. Click **Upload and Process**.
5. Observe the high-speed processing feedback. Point out that the system detected:
   * **Deblurring & Deskewing Filter**: Automatic contrast enhancement.
   * **Bilingual Text Processing**: Successful parallel extraction of English and Hindi (Devanagari) labels.
   * **Validation Errors**: Note that the validation status transitions to **"FAILED"** because some required business fields failed validation rules or fell below the minimum confidence score of 60%.

### **Phase 3: The Human-in-the-Loop Review Canvas**
1. Click on the **"Human Review Queue"** in the navigation bar.
2. Point out that the document you just uploaded is now in the review queue as **"PENDING"** with a visual warning tag.
3. Click the **"Review"** button.
4. **Wow Factor**: Highlight the interactive side-by-side layout:
   * On the left: The original document with dynamic, bounding boxes overlaying the image.
   * On the right: The key-value fields. Hover your mouse over any text field on the right (e.g., *Account Holder Name*, *DOB*, *Father's Name*) and show how the **bounding box on the document image instantly highlights in red/yellow** to indicate its exact location on the form.
5. Demonstrate bilingual rendering: point out the raw text box showing Devanagari Hindi labels extracted from the form (e.g., **"नाम (Name)"**, **"जन्म तिथि (DOB)"**).
6. Edit a field to correct a typo (e.g., adjust the confidence level or fill in a missing value), and click **"Approve & Submit"**.
7. Explain that this action automatically commits the clean record to the database, updates the live metrics, and prepares it for secure webhook delivery.

### **Phase 4: Webhook Dispatch & Security Verification**
1. Scroll down to the **"Webhook Logs & Deliveries"** section.
2. Point out the newly recorded webhook callback.
3. Explain the security implementation:
   * Every callback includes a custom header: `X-Hub-Signature-256`.
   * This signature is generated using a secure SHA-256 HMAC hash of the payload and a secret key, ensuring downstream consumer endpoints can verify the authenticity and integrity of the data.

### **Phase 5: Concluding with Analytics & Performance**
1. Return to the main **Metrics Dashboard**.
2. Show the real-time charts displaying the distribution of error types, confidence scores, and processing queues.
3. Conclude by summarizing:
   * **Efficiency**: The pipeline runs entirely on standard CPUs without demanding expensive GPU resources.
   * **Production Readiness**: Features dual-mode flexibility, robust schema validation, high-accuracy bilingual capabilities, and fully sandboxed human oversight.

---

## Running Automated Unit Tests
To verify the system's integration stability, you can execute the mock integration test suite:
```powershell
cd backend
..\venv\Scripts\Activate.ps1
$env:PYTHONPATH="."
python -m unittest ../tests/test_pipeline.py
```
*Expected Output: All tests run and pass in under 2 seconds.*

