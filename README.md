# 🏭 RCPL IMPREGNATION MONITOR
###   AI-Powered Industrial Basket Tracking & Process Monitoring System

<p align="center">
  <img src="https://img.shields.io/badge/Platform-Industrial%20AI-1769E0?style=for-the-badge" />
  <img src="https://img.shields.io/badge/Python-3.10--3.12-3776AB?style=for-the-badge&logo=python&logoColor=white" />
  <img src="https://img.shields.io/badge/React-Vite-61DAFB?style=for-the-badge&logo=react&logoColor=black" />
  <img src="https://img.shields.io/badge/FastAPI-Backend-009688?style=for-the-badge&logo=fastapi&logoColor=white" />
  <img src="https://img.shields.io/badge/YOLO-AI%20Detection-8A2BE2?style=for-the-badge" />
</p>

<p align="center">
  <b>Real-Time CCTV Monitoring • AI Basket Detection • Four-Tank Tracking • Automated Batch Management • Industrial Analytics</b>
</p>

---

## 📌 Project Overview

**RCPL Impregnation Monitor** is an AI-powered industrial monitoring and basket tracking application designed to monitor loaded baskets throughout a four-stage impregnation process.

The system integrates CCTV video streams, a custom-trained YOLO object detection model, ByteTrack object tracking, and a real-time process monitoring engine.

It automatically detects loaded baskets, tracks their movement between four industrial zones, calculates process durations, records zone visits, and maintains a complete event history for every basket.

### 🎯 Key Objectives

- Automate industrial basket monitoring using AI.
- Track every loaded basket across four process tanks.
- Maintain individual batch records and process timers.
- Reduce manual monitoring and tracking errors.
- Detect abnormal movements and process deviations.
- Provide real-time dashboards, alerts, and reports.
- Maintain traceable production and audit records.

---

## ✨ Key Features

| Module | Features |
|---|---|
| 🤖 AI Detection | Custom YOLO model, object detection, confidence filtering |
| 🎥 Live Monitoring | CCTV / RTSP streams, live annotated video |
| 📦 Basket Tracking | ByteTrack, individual basket tracking |
| 🏭 Four-Tank Engine | Z1, Z2, Z3, Z4 process monitoring |
| 📊 Dashboard | Production overview, active batches, process status |
| 📋 Batch Management | Batch IDs, zone history, timestamps |
| ⏱️ Process Timers | Zone-wise duration and total processing time |
| 🚨 Alerts & Anomalies | Missing detections, skipped zones, abnormal events |
| ✅ Review & Approval | Manual verification and review queue |
| 📈 Reports & Analytics | Excel reports and production summaries |
| 👥 Shift Management | Shift-based monitoring |
| 🔐 Authentication | Role-based access and secure sessions |
| ⚙️ Settings | Detection and process configuration |
| 📝 Audit Logs | Traceable system activity |
| 💾 Backup & Restore | Database backup and recovery |
| 🔔 Notifications | System alerts and notifications |

---

## 🏭 Four-Zone Industrial Process

The system tracks loaded baskets through the following sequence:

<p align="center">
  <b>ZONE 1 → ZONE 2 → ZONE 3 → ZONE 4</b>
</p>

```mermaid
flowchart LR
    A["🟢 Z1<br/>VIP"] --> B["🔵 Z2<br/>Drain Tank 1"]
    B --> C["🟣 Z3<br/>Drain Tank 2"]
    C --> D["🟠 Z4<br/>Cold Water Tank"]
    D --> E["✅ Batch Completed"]

    style A fill:#1769E0,color:#fff
    style B fill:#087E8B,color:#fff
    style C fill:#6941C6,color:#fff
    style D fill:#D97706,color:#fff
    style E fill:#12B76A,color:#fff
```

### Zone Configuration

| Zone | Process Name | Sequence |
|---|---|---:|
| Z1 | VIP | 1 |
| Z2 | Drain Tank 1 | 2 |
| Z3 | Drain Tank 2 | 3 |
| Z4 | Cold Water Tank | 4 |

Each basket receives an independent batch record, including entry time, exit time, zone duration, and event history.

---

## 🤖 AI Detection & Tracking

### Custom YOLO Model

Model location:

`backend/models/best.pt`

Supported detection classes:

| Class ID | Object | Purpose |
|---:|---|---|
| 0 | Crane Hook | Supplementary tracking evidence |
| 1 | Empty Basket | Detection only; no batch creation |
| 2 | Loaded Basket | Main production tracking object |

### Tracking Pipeline

```mermaid
flowchart TD
    A["📹 CCTV / Video Input"] --> B["🎞️ OpenCV Frame Processing"]
    B --> C["🤖 Custom YOLO Detection"]
    C --> D["🔗 ByteTrack Object Tracking"]
    D --> E["🏭 Four-Zone Detection"]
    E --> F["📦 Batch Management Engine"]
    F --> G["⏱️ Process Timers"]
    F --> H["📝 Event History"]
    G --> I["📊 Real-Time Dashboard"]
    H --> I

    style A fill:#1769E0,color:#fff
    style C fill:#6941C6,color:#fff
    style F fill:#087E8B,color:#fff
    style I fill:#12B76A,color:#fff
```

---

## 📦 Batch Management Logic

### Batch Creation

A new batch is created only when a loaded basket:

- Is detected inside Z1.
- Reaches at least 80% zone-entry overlap.
- Remains confirmed for at least 2 seconds.

Batch ID format:

`RCPL-YYYYMMDD-NNNN`

### Batch Status

| Status | Description |
|---|---|
| 🟢 ACTIVE | Basket currently being processed |
| 🟡 NEEDS_REVIEW | Ambiguous identity or abnormal process |
| 🔵 COMPLETED | All four zones completed successfully |
| 🔴 INCOMPLETE | Required zones were not completed |

### Tracking Reliability

- Basket disappearance is not automatically treated as zone exit.
- Hidden baskets retain their existing batch identity.
- Ambiguous tracker identity triggers manual review.
- Duplicate events are prevented through database constraints.
- Out-of-order zone transitions are flagged.
- Empty baskets never create production batches.
- Process durations are calculated from event timestamps.

---

## 🛠️ Technology Stack

### Backend

| Technology | Purpose |
|---|---|
| Python | Core programming |
| FastAPI | REST API |
| OpenCV | Video processing |
| Ultralytics YOLO | Object detection |
| ByteTrack | Object tracking |
| SQLAlchemy | Database ORM |
| SQLite | Default database |
| PostgreSQL | Optional production database |
| WebSocket | Real-time updates |
| openpyxl | Excel report generation |

### Frontend

| Technology | Purpose |
|---|---|
| React | User interface |
| Vite | Frontend build system |
| Tailwind CSS | Styling |
| JavaScript | Application logic |

---

## 🏗️ System Architecture

```mermaid
flowchart TB
    A["CCTV Cameras / Video Upload"] --> B["FastAPI Backend"]
    B --> C["OpenCV Video Processing"]
    C --> D["YOLO Detection"]
    D --> E["ByteTrack Tracking"]
    E --> F["Four-Zone Engine"]
    F --> G["Batch Management"]
    G --> H[("SQLite / PostgreSQL")]
    G --> I["WebSocket"]
    I --> J["React Dashboard"]
    H --> K["Reports & Analytics"]
    J --> L["Industrial Monitoring UI"]

    style B fill:#1769E0,color:#fff
    style D fill:#6941C6,color:#fff
    style G fill:#087E8B,color:#fff
    style H fill:#D97706,color:#fff
    style J fill:#12B76A,color:#fff
```

---

## 📁 Project Structure

```text
RCPL_IMPREGNATION_MONITOR/
│
├── backend/
│   ├── app/
│   │   ├── api/
│   │   ├── batch_manager/
│   │   ├── core/
│   │   ├── database/
│   │   ├── detection/
│   │   ├── events/
│   │   ├── reports/
│   │   ├── tracking/
│   │   ├── websocket/
│   │   ├── zones/
│   │   └── services/
│   │
│   ├── models/
│   │   └── best.pt
│   ├── scripts/
│   ├── tests/
│   ├── main.py
│   ├── pyproject.toml
│   ├── requirements.txt
│   ├── .env.example
│   └── README.md
│
├── frontend/
│   ├── src/
│   │   ├── components/
│   │   ├── pages/
│   │   └── ...
│   ├── tests/
│   ├── package.json
│   ├── vite.config.js
│   └── README.md
│
├── docs/
│   ├── FEATURE_MATRIX.md
│   ├── ARCHITECTURE.md
│   ├── SECURITY.md
│   ├── DEPLOYMENT.md
│   └── API_REFERENCE.md
│
└── README.md
```

---

# 🚀 Installation & Setup

## 1. System Requirements

| Requirement | Version |
|---|---|
| Operating system | Linux, Windows |
| Python | 3.12 |
| Node.js | 18+ |
| npm | Compatible with Node.js |
| RAM | 8 GB recommended |
| GPU | Optional NVIDIA GPU |
| Storage | Depends on model and video files |

## 2. Clone Repository

```bash
git clone https://github.com/suganraja/AI-CONTROL-SYSTEM.git
```

```bash
cd AI-CONTROL-SYSTEM
```

## 3. Backend Setup

## Ruban test

### Linux

```bash
cd backend
uv sync
source .venv/bin/activate
uv run scripts/ensure_env_secrets.py
```

### Windows (PowerShell)

```powershell
Set-Location backend
uv sync
.venv\Scripts\Activate.ps1
uv run scripts/ensure_env_secrets.py
```

For Windows Command Prompt, use `.venv\Scripts\activate.bat` instead. Activation is optional when using `uv run`. `uv sync` creates the Python virtual environment and installs dependencies. Secret setup creates `backend/.env` if needed and generates local keys. Keep `.env` private. Preserve the existing camera encryption key when using a database containing encrypted camera credentials.

Create the first Super Admin once, from `backend/`:

```bash
uv run scripts/create_super_admin.py
```

## 4. Frontend Setup

In another terminal, install frontend packages.

```bash
cd frontend
npm ci
```

On Windows PowerShell, use `Set-Location frontend` instead of `cd frontend`; `npm ci` is the same.

---

## ▶️ Running the Application

Start the backend from `backend/` on Linux or Windows:

```bash
uv run main.py
```

Start the frontend from `frontend/` in a second terminal, on either OS:

```bash
npm run dev
```

Open in your browser:

**http://localhost:5173**

For a single-port build, run `npm run build` in `frontend/`; FastAPI serves the generated UI at **http://localhost:8000**.

---

## 🎥 First-Time Application Workflow

1. **Video Upload** – Upload an MP4 recording.
2. **Zone Setup** – Configure Z1, Z2, Z3, and Z4 polygons.
3. **Camera Management** – Configure and test CCTV cameras.
4. **Live Monitoring** – Start AI-powered detection.
5. **Batch Management** – Monitor basket records and transitions.
6. **Process Monitoring** – View tank timers and durations.
7. **Review & Approval** – Review ambiguous tracking events.
8. **Reports & Analytics** – Export stored production records to Excel.

---

## 📊 Reports & Analytics

The reporting module supports:

- Batch summaries.
- Zone-wise visit records.
- Event history.
- Date-range filtering.
- Excel exports.
- Production monitoring analytics.

Excel workbook sheets:

| Sheet | Contents |
|---|---|
| Batches | Batch records |
| Zone Visits | Zone entry and exit history |
| Event History | Stored batch events |

**SAP Integration:** Direct SAP integration is a future integration capability unless a working SAP connector has been configured and verified. Do not assume SAP connectivity is already active.

---

## 🔐 Security

The application includes security-focused functionality:

- Authentication hardening.
- Login lockout.
- Server-side logout.
- Role-based access.
- Protected camera credentials.
- Environment-based secrets.
- Audit logging.
- Backup and restore functionality.

### Important Security Rules

- Never upload `.env` files.
- Never publish API keys, passwords, or database credentials.
- Keep encryption keys secure.
- Do not expose camera RTSP credentials in frontend responses.
- Restrict access to production databases and backup files.

---

## 🧪 Testing

Run backend tests from `backend/`:

```bash
uv run pytest tests -q
```

Run the sample video end-to-end test from `backend/`:

```bash
uv run tests/e2e_sample_video.py /path/to/video.mp4 /path/to/output
```

Run frontend tests from `frontend/` with `npm test`. The automated tests cover backend engine/API functionality and frontend API helpers.

---

## 🗄️ Database Support

| Database | Support |
|---|---|
| SQLite | Default |
| PostgreSQL | Optional configuration |

PostgreSQL configuration example:

```env
DATABASE_URL=postgresql+psycopg2://USER:PASSWORD@HOST:5432/DATABASE
```

Install the PostgreSQL driver:

```bash
pip install psycopg2-binary
```

Production PostgreSQL deployment should be independently configured and tested.

---

## 🔮 Future Enhancements

- 🔌 PLC / SCADA integration.
- 🏭 Industrial IoT integration.
- 📡 Multi-camera centralized monitoring.
- 📈 Advanced production analytics.
- 🔗 SAP integration.
- ☁️ Centralized deployment.
- 📱 Mobile monitoring.
- 🔔 Advanced notification integrations.

---

## 📚 Documentation

Detailed technical documentation is available in the `docs/` directory:

| Document | Description |
|---|---|
| `FEATURE_MATRIX.md` | Feature list and module coverage |
| `ARCHITECTURE.md` | System architecture |
| `SECURITY.md` | Security implementation |
| `DEPLOYMENT.md` | Deployment instructions |
| `API_REFERENCE.md` | API endpoints and usage |

---

## 👨‍💻 Development & Contribution

Contributions, improvements, and technical feedback are welcome.

1. Fork the repository.
2. Create a feature branch.
3. Implement and test your changes.
4. Submit a pull request.

Please preserve the existing API contracts, four-zone tracking engine, YOLO model integration, ByteTrack functionality, batch management, and video processing behaviour when making changes.

---

## 📄 License

Specify the project's intended license before distributing or reusing the source code.

---

<p align="center">
  <b>🏭 RCPL IMPREGNATION MONITOR</b>
  <br/>
  <i>Intelligent Industrial Monitoring Through AI & Computer Vision</i>
  <br/><br/>
  <b>Built with Python • FastAPI • YOLO • ByteTrack • React</b>
</p>
