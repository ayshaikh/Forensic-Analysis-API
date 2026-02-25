import sqlite3
from pathlib import Path
from fastapi import FastAPI, HTTPException
from fastapi.responses import JSONResponse
# --- NEW: Import CORS Middleware ---
from fastapi.middleware.cors import CORSMiddleware
import json

# --- Configuration ---
OUTPUT_BASE_DIR = Path("output")

# --- FastAPI App Initialization ---
app = FastAPI(
    title="Forensic Analysis API",
    description="An API to serve processed UFDR case data.",
    version="1.0.0"
)

# This allows frontend applications to make requests to this API.
# Configure allowed_origins with specific frontend URLs for production.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # TODO: Replace with specific frontend URLs in production
    allow_credentials=True,
    allow_methods=["*"],  # Allows all methods (GET, POST, etc.)
    allow_headers=["*"],  # Allows all headers
)

# --- Helper Function ---
def get_db_connection(case_name: str):
    """Establishes a connection to the SQLite database for a given case."""
    db_path = OUTPUT_BASE_DIR / case_name / f"{case_name}.db"
    if not db_path.exists():
        raise HTTPException(status_code=404, detail=f"Case '{case_name}' not found.")
    
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row  # This allows accessing columns by name
    return conn

# --- API Endpoints ---

@app.get("/cases", tags=["Cases"])
async def list_processed_cases():
    """Lists all available cases that have been processed and have an output directory."""
    if not OUTPUT_BASE_DIR.exists():
        return {"cases": []}
    
    cases = [d.name for d in OUTPUT_BASE_DIR.iterdir() if d.is_dir()]
    return {"cases": cases}

@app.get("/case/{case_name}/timeline", tags=["Case Data"])
async def get_timeline(case_name: str):
    """Retrieves the chronological timeline of events for a specific case."""
    conn = get_db_connection(case_name)
    cursor = conn.cursor()
    cursor.execute("SELECT timestamp, event_type, summary FROM timeline_events ORDER BY timestamp ASC")
    timeline = [dict(row) for row in cursor.fetchall()]
    conn.close()
    return JSONResponse(content=timeline)

@app.get("/case/{case_name}/entities", tags=["Case Data"])
async def get_entities(case_name: str):
    """Retrieves all extracted entities (emails, phone numbers) for a specific case."""
    conn = get_db_connection(case_name)
    cursor = conn.cursor()
    cursor.execute("SELECT entity_type, value FROM entities ORDER BY entity_type, value")
    entities = [dict(row) for row in cursor.fetchall()]
    conn.close()
    return JSONResponse(content=entities)

@app.get("/case/{case_name}/anomalies", tags=["Case Data"])
async def get_anomalies(case_name: str):
    """Retrieves all detected anomalies (gaps, spikes) for a specific case."""
    conn = get_db_connection(case_name)
    cursor = conn.cursor()
    cursor.execute("SELECT anomaly_type, start_time, end_time, description FROM anomalies ORDER BY start_time")
    anomalies = [dict(row) for row in cursor.fetchall()]
    conn.close()
    return JSONResponse(content=anomalies)

@app.get("/case/{case_name}/link_graph", tags=["Case Data"])
async def get_link_graph(case_name: str):
    """Retrieves the link analysis graph data (nodes and links) for a specific case."""
    conn = get_db_connection(case_name)
    cursor = conn.cursor()
    cursor.execute("SELECT graph_data FROM link_graph WHERE case_name = ?", (case_name,))
    result = cursor.fetchone()
    conn.close()
    if not result or not result["graph_data"]:
        raise HTTPException(status_code=404, detail="Link graph data not found for this case.")
    
    return JSONResponse(content=json.loads(result["graph_data"]))