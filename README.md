# FinSight — AI-Powered Personal Financial Management and Decision Support Platform

FinSight is an MCA academic project that combines personal financial management with agentic AI and machine learning decision support using simulated financial accounts and simulated UPI payments.

---

## 🛠 Technology Stack

- **Mobile Application:** React Native + Expo + TypeScript
- **Backend:** Python + FastAPI + Uvicorn
- **Database:** PostgreSQL (to be configured in Milestone 2)
- **AI/ML:** Python, Pandas, scikit-learn (future milestone)
- **Agentic AI:** LLM with controlled tool calling (future milestone)
- **Version Control:** Git

---

## 📁 Project Structure

```text
FinSight/
├── mobile/                  # React Native / Expo mobile application
│   ├── assets/              # App icons, splash screens, and images
│   ├── App.tsx              # Main connection test screen & health dashboard
│   ├── app.json             # Expo project configuration
│   ├── package.json         # Mobile dependencies and run scripts
│   ├── tsconfig.json        # TypeScript configuration
│   ├── .env.example         # Template for mobile environment variables
│   └── .env                 # Local environment config (API URL)
│
├── backend/                 # Python FastAPI backend
│   ├── alembic/             # Database migration environment & versions
│   ├── app/
│   │   ├── __init__.py
│   │   ├── database.py      # SQLAlchemy engine, session, and connection check
│   │   └── main.py          # FastAPI application with CORS and health endpoints
│   ├── .venv/               # Python virtual environment
│   ├── alembic.ini          # Alembic migration configuration
│   ├── requirements.txt     # Python backend dependencies
│   └── .env.example         # Template for backend environment variables
│
├── .gitignore               # Root Git ignore rules (node_modules, .venv, .env)
└── README.md                # Project documentation and run guide
```

---

## 🚀 Getting Started

### 1. Start the FastAPI Backend

Open a PowerShell terminal in the project root:

```powershell
# 1. Navigate to the backend directory
cd backend

# 2. Activate the virtual environment
.\.venv\Scripts\Activate.ps1

# 3. Start the FastAPI development server
python -m uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
```

- The API will be available at: `http://localhost:8000`
- Interactive API Documentation (Swagger UI): `http://localhost:8000/docs`
- Health Check Endpoint: `http://localhost:8000/api/health`

---

### 2. Start the Expo Mobile App

Open a **separate** PowerShell terminal in the project root:

```powershell
# 1. Navigate to the mobile directory
cd mobile

# 2. Start the Expo development server
npx.cmd expo start
```

---

### 📱 Connecting from a Physical Smartphone (Expo Go)

When testing on a real phone via the **Expo Go** app:

1. **Ensure Same Wi-Fi:** Connect your phone and development PC to the same Wi-Fi network.
2. **Find Your PC's Local IP:**
   Open PowerShell and run:
   ```powershell
   ipconfig
   ```
   Look for the **IPv4 Address** under your active Wi-Fi adapter (for example: `192.168.1.45`).
3. **Configure the App:**
   - **Option A (In-App):** Open the FinSight app on your phone, enter `http://192.168.1.45:8000` into the *Backend API URL* text box, and tap **Test Connection**.
   - **Option B (.env file):** Set `EXPO_PUBLIC_API_URL=http://192.168.1.45:8000` inside `mobile/.env`.
4. **Backend Accessibility:** The backend runs with `--host 0.0.0.0`, allowing inbound connections from your local network.

---

## 🧪 Verification & Testing

- **Backend Health Check:**
  ```powershell
  Invoke-RestMethod -Uri "http://127.0.0.1:8000/api/health" -Method Get
  ```
  Expected output:
  ```json
  {
    "status": "ok",
    "service": "FinSight API"
  }
  ```

- **Mobile TypeScript Verification:**
  ```powershell
  cd mobile
  npx.cmd tsc --noEmit
  ```

---

## 🗄 Database Migrations (Alembic)

Database schema migrations are managed via **Alembic** and integrated with SQLAlchemy `Base.metadata` and `backend/.env`.

To manage migrations, open a PowerShell terminal in `backend/`:

```powershell
cd backend
.\.venv\Scripts\Activate.ps1

# Check current migration revision applied to database
alembic current

# Show available migration heads
alembic heads

# Create a new migration revision based on SQLAlchemy models (autogenerate)
alembic revision --autogenerate -m "migration_description"

# Apply all pending migrations to the database
alembic upgrade head

# Roll back the latest migration revision
alembic downgrade -1
```

> **Security Note:** Alembic dynamically loads database configuration from `app.database`, utilizing `backend/.env` at runtime. Database credentials are never stored in `alembic.ini` or migration scripts.

---

## 📅 Milestones

- [x] **Milestone 1: Minimal Mobile-to-Backend Connection** (Completed)
- [ ] **Milestone 2: PostgreSQL Database & User Authentication**
- [ ] **Milestone 3: Simulated Financial Accounts & Dashboard**
- [ ] **Milestone 4: Simulated UPI Payment Flow**
- [ ] **Milestone 5: ML Expense Analytics Engine**
- [ ] **Milestone 6: Agentic AI Financial Assistant**
- [ ] **Milestone 7: End-to-End Testing & Project Documentation**
