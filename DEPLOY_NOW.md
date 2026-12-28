# URGENT: Deploy RegulaFlow for Judge Review (by 10 AM)

## What You Have ✅
- ✅ Full A2A v1.0 implementation with Agent Card at `/.well-known/agent-card.json`
- ✅ JSON-RPC endpoint at `/a2a/v1`
- ✅ Three working agents: `obligation_derivation`, `gap_triage`, `impact_analysis`
- ✅ All capabilities accessible through single agent
- ✅ FastAPI backend + React frontend ready

## FASTEST DEPLOYMENT: Render.com (15-20 minutes)

### Step 1: Create Render Account (2 min)
1. Go to https://render.com/
2. Sign up with GitHub (fastest) or email
3. Verify email if needed

### Step 2: Create PostgreSQL Database (3 min)
1. Click "New +" → "PostgreSQL"
2. Name: `regulaflow-db`
3. Database: `regulaflow`
4. User: `regulaflow_app`
5. Plan: **Free**
6. Click "Create Database"
7. **COPY the Internal Database URL** (starts with `postgresql://`)

### Step 3: Deploy Backend (8 min)
1. Click "New +" → "Web Service"
2. Choose "Public Git repository"
3. Repository URL: If you have this on GitHub, paste it. Otherwise:
   
   **Option A: Quick GitHub Push**
   ```bash
   cd "c:\Users\ksais\Downloads\RegulaFlow-main\RegulaFlow-main"
   git init
   git add .
   git commit -m "Initial commit for deployment"
   # Create repo on GitHub, then:
   git remote add origin https://github.com/YOUR_USERNAME/RegulaFlow.git
   git push -u origin main
   ```
   
   **Option B: Direct Deploy (Faster)**
   - Use Render's GitHub integration
   - Or upload as ZIP

4. Configure:
   - Name: `regulaflow-backend`
   - Runtime: **Python 3**
   - Build Command: `pip install -r requirements.txt`
   - Start Command: `cd backend && alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port $PORT`
   
5. Environment Variables (click "Add Environment Variable"):
   ```
   DATABASE_URL = [paste the Internal Database URL from Step 2]
   SECRET_KEY = [click "Generate" for random value]
   APP_ENV = production
   PYTHON_VERSION = 3.11.9
   ```

6. Click "Create Web Service"
7. Wait for deployment (~5 min)
8. **COPY your backend URL**: `https://regulaflow-backend-xxxx.onrender.com`

### Step 4: Verify A2A is Working (2 min)
Test these URLs in browser:
```
https://your-backend-url.onrender.com/.well-known/agent-card.json
https://your-backend-url.onrender.com/api/v1/health
https://your-backend-url.onrender.com/docs
```

### Step 5: Test A2A with curl (2 min)
```bash
# Test Agent Card
curl https://your-backend-url.onrender.com/.well-known/agent-card.json

# Test A2A endpoint
curl -X POST https://your-backend-url.onrender.com/a2a/v1 \
  -H "Content-Type: application/json" \
  -H "A2A-Version: 1.0" \
  -d '{
    "jsonrpc": "2.0",
    "id": "test-1",
    "method": "SendMessage",
    "params": {
      "message": {
        "messageId": "msg-test-1",
        "role": "ROLE_USER",
        "parts": [{
          "text": "Triage open compliance gaps"
        }]
      }
    }
  }'
```

## ALTERNATIVE: Railway.app (Even Faster - 10 minutes)

### Quick Railway Deployment
1. Go to https://railway.app/
2. Sign up with GitHub
3. Click "New Project" → "Deploy from GitHub repo"
4. Connect your GitHub account
5. Select RegulaFlow repository
6. Railway auto-detects Python
7. Add PostgreSQL:
   - Click "New" → "Database" → "PostgreSQL"
   - Railway auto-connects it via `DATABASE_URL`
8. Add environment variables:
   ```
   SECRET_KEY = [generate random string]
   APP_ENV = production
   ```
9. Deploy! Railway handles everything automatically

### Railway Public URL
- Click on your service → Settings → Generate Domain
- Your backend will be at: `https://regulaflow-production-xxxx.up.railway.app`

## EMAIL RESPONSE TO JUDGE

**Subject: RegulaFlow Agent Deployment Details - [Your Team Name]**

Hi Santhosh,

Please find our running app details below:

**1. Deployed Cloud Service (Free Tier):**
- Backend URL: https://[your-backend-url]
- Agent Card: https://[your-backend-url]/.well-known/agent-card.json
- API Documentation: https://[your-backend-url]/docs

**2. A2A Implementation:**
✅ Fully implemented A2A v1.0 protocol
- Agent Card discovery: `/.well-known/agent-card.json`
- JSON-RPC 2.0 endpoint: `/a2a/v1`
- Supported methods: `SendMessage`, `GetTask`, `ListTasks`, `CancelTask`
- Protocol version header: `A2A-Version: 1.0`

**3. Agent Card (Well-Known):**
✅ Published at: https://[your-backend-url]/.well-known/agent-card.json
- Includes agent metadata, capabilities, and skill definitions
- ETag caching support
- CORS enabled for discoverability

**4. Single Agent with All Capabilities:**
✅ **RegulaFlow Compliance Agent** exposes all capabilities:
   - **Skill 1:** `obligation_derivation` - Derives compliance obligations from regulatory documents
   - **Skill 2:** `gap_triage` - Triages open compliance gaps by risk and deadline
   - **Skill 3:** `impact_analysis` - Analyzes impact of regulatory changes

**Testing the A2A Endpoint:**
```bash
curl -X POST https://[your-backend-url]/a2a/v1 \
  -H "Content-Type: application/json" \
  -H "A2A-Version: 1.0" \
  -d '{
    "jsonrpc": "2.0",
    "id": "1",
    "method": "SendMessage",
    "params": {
      "message": {
        "messageId": "demo-msg-1",
        "role": "ROLE_USER",
        "parts": [{"text": "Triage open compliance gaps"}]
      }
    }
  }'
```

**Tech Stack:**
- Backend: Python 3.11 + FastAPI
- Database: PostgreSQL (with pgvector support)
- A2A Protocol: v1.0 JSON-RPC 2.0 binding
- Deployment: Render.com / Railway.app (Free Tier)

Please let me know if you need any additional information or access.

Thanks,
[Your Team Name]

---

## TROUBLESHOOTING

### If deployment fails:
1. **Check logs** in Render/Railway dashboard
2. **Verify DATABASE_URL** is set correctly
3. **Ensure Python 3.11** is specified
4. **Check requirements.txt** is in root directory

### If Agent Card returns 404:
- Verify backend is running: `https://your-url/api/v1/health`
- Check the route is at root, not under `/api/v1`

### If A2A returns version error:
- Ensure header: `A2A-Version: 1.0`
- Check response includes `A2A-Version` header

## KEY FILES PREPARED FOR YOU:
- ✅ `requirements.txt` - Python dependencies
- ✅ `render.yaml` - Render deployment config
- ✅ `nixpacks.toml` - Railway deployment config
- ✅ `Procfile` - Alternative deployment config

## TIME ESTIMATE:
- Render: 15-20 minutes
- Railway: 10-15 minutes
- Testing: 5 minutes
- **Total: 20-25 minutes** ⏰

## NEXT STEPS RIGHT NOW:
1. Choose platform (Railway is faster)
2. Create account
3. Deploy backend + database
4. Get public URL
5. Test Agent Card URL
6. Send email to judge

**YOU CAN DO THIS! 🚀**
