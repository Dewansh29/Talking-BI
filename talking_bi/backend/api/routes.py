from fastapi import APIRouter, UploadFile, File, HTTPException
from pydantic import BaseModel
from backend.services.data_parser import extract_csv_schema, extract_db_schema
from backend.agents.data_agent import talking_bi_app
from langchain_core.messages import HumanMessage
import uuid
import os
import json
import requests
import re
from fastapi import Depends
from sqlalchemy.orm import Session
from backend.core.database import get_db
from backend.core.models import User
from backend.core.auth import get_password_hash, verify_password, create_access_token, get_current_user
from groq import Groq

router = APIRouter()

# ENFORCE ABSOLUTE PATHING
CURRENT_DIR = os.path.dirname(os.path.abspath(__file__)) 
BACKEND_DIR = os.path.dirname(CURRENT_DIR) 
UPLOAD_DIR = os.path.join(BACKEND_DIR, "uploads")
os.makedirs(UPLOAD_DIR, exist_ok=True)

class ChatRequest(BaseModel):
    query: str
    file_id: str
    filename: str
    schema_info: dict

class UserCreate(BaseModel):
    email: str
    password: str

class UserLogin(BaseModel):
    email: str
    password: str

class URLUploadRequest(BaseModel):
    url: str

class DatabaseConnectRequest(BaseModel):
    connection_string: str
    username: str = ""
    password: str = ""
    display_name: str = "external_db"

@router.post("/signup")
def signup(user: UserCreate, db: Session = Depends(get_db)):
    db_user = db.query(User).filter(User.email == user.email).first()
    if db_user:
        raise HTTPException(status_code=400, detail="Email already registered")
    
    hashed_password = get_password_hash(user.password)
    new_user = User(email=user.email, hashed_password=hashed_password)
    db.add(new_user)
    db.commit()
    db.refresh(new_user)
    
    access_token = create_access_token(data={"sub": str(new_user.id)})
    return {"access_token": access_token, "token_type": "bearer"}

@router.post("/login")
def login(user: UserLogin, db: Session = Depends(get_db)):
    db_user = db.query(User).filter(User.email == user.email).first()
    if not db_user or not verify_password(user.password, db_user.hashed_password):
        raise HTTPException(status_code=401, detail="Invalid email or password")
    
    access_token = create_access_token(data={"sub": str(db_user.id)})
    return {"access_token": access_token, "token_type": "bearer"}

@router.post("/upload-csv")
async def upload_csv(file: UploadFile = File(...), current_user: dict = Depends(get_current_user)):
    if not file.filename.endswith('.csv'):
        raise HTTPException(status_code=400, detail="Only CSV files are allowed.")
    
    contents = await file.read()
    file_id = str(uuid.uuid4())
    
    schema_info = extract_csv_schema(contents, file.filename, file_id)
    
    if "error" in schema_info:
        raise HTTPException(status_code=500, detail=f"Error parsing CSV: {schema_info['error']}")
        
    return {
        "message": "File uploaded and converted to SQL successfully",
        "file_id": file_id,
        "schema": schema_info
    }

@router.post("/upload-csv-url")
def upload_csv_url(req: URLUploadRequest, current_user: dict = Depends(get_current_user)):
    try:
        url = req.url
        # Handle Google Drive view URLs
        drive_match = re.search(r"drive\.google\.com/file/d/([^/]+)", url)
        if drive_match:
            file_id = drive_match.group(1)
            url = f"https://drive.google.com/uc?export=download&id={file_id}"
            
        print(f"Fetching CSV from: {url}")
        response = requests.get(url, timeout=15)
        response.raise_for_status()
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Failed to fetch CSV from URL: {str(e)}")
    
    filename = req.url.split("/")[-1]
    if not filename.endswith(".csv"):
        filename = "downloaded_data.csv"
        
    contents = response.content
    file_id = str(uuid.uuid4())
    
    schema_info = extract_csv_schema(contents, filename, file_id)
    
    if "error" in schema_info:
        raise HTTPException(status_code=500, detail=f"Error parsing CSV from URL: {schema_info['error']}")
        
    return {
        "message": "CSV imported from URL successfully",
        "file_id": file_id,
        "schema": schema_info
    }

@router.post("/connect-database")
def connect_database(req: DatabaseConnectRequest, current_user: dict = Depends(get_current_user)):
    """
    Accept an external database connection string (SQLAlchemy format),
    optional username/password, dump all tables to a local SQLite file,
    and return the same schema format used by /upload-csv so the rest of
    the pipeline (chat, dashboard) works without any changes.
    """
    connection_string = req.connection_string.strip()

    # If username/password are provided separately, try to embed them.
    # This handles cases where the user provides a bare dialect string like
    # "postgresql://host/dbname" and fills the user/pass fields separately.
    if req.username and req.password:
        try:
            from sqlalchemy.engine import make_url
            from sqlalchemy.engine.url import URL
            parsed = make_url(connection_string)
            connection_string = parsed.set(
                username=req.username,
                password=req.password
            ).render_as_string(hide_password=False)
        except Exception:
            # If parsing fails fall back to the raw string
            pass

    file_id = str(uuid.uuid4())
    schema_info = extract_db_schema(connection_string, file_id, req.display_name)

    if "error" in schema_info:
        raise HTTPException(status_code=400, detail=f"Database connection failed: {schema_info['error']}")

    return {
        "message": "Database connected and schema extracted successfully",
        "file_id": file_id,
        "schema": schema_info
    }

@router.post("/chat")
async def chat_with_data(request: ChatRequest, current_user: dict = Depends(get_current_user)):
    db_path = request.schema_info.get("db_path", os.path.join(UPLOAD_DIR, f"{request.file_id}.db"))
    
    if not os.path.exists(db_path):
        raise HTTPException(status_code=404, detail="Database not found. Please upload again.")
    
    schema_str = json.dumps(request.schema_info, indent=2)
    
    initial_state = {
        "messages": [HumanMessage(content=request.query)],
        "schema_info": schema_str,
        "file_path": db_path 
    }
    
    # CRITICAL FIX: MemorySaver requires this config, or it crashes instantly!
    config = {"configurable": {"thread_id": request.file_id}}
    
    try:
        # We pass the config here so LangGraph knows which memory thread to use
        final_state = talking_bi_app.invoke(initial_state, config=config)
        final_answer = final_state["messages"][-1].content
        
        chart_dict = {}
        kpi_dict = {}
        
        # Isolate only the messages from the CURRENT chat turn
        messages = final_state["messages"]
        current_turn_messages = []
        for msg in reversed(messages):
            current_turn_messages.insert(0, msg)
            if isinstance(msg, HumanMessage):
                break 
        
        for msg in current_turn_messages:
            if hasattr(msg, 'content') and isinstance(msg.content, str):
                if "CHART_GENERATED:" in msg.content:
                    parts = msg.content.split("CHART_GENERATED:")
                    for part in parts[1:]:
                        try:
                            chart_data = json.loads(part.strip())
                            chart_dict[chart_data.get("title", "Untitled Chart")] = chart_data
                        except json.JSONDecodeError:
                            pass 
                            
                if "KPI_GENERATED:" in msg.content:
                    parts = msg.content.split("KPI_GENERATED:")
                    for part in parts[1:]:
                        try:
                            kpi_data = json.loads(part.strip())
                            kpi_dict[kpi_data.get("title", "Untitled KPI")] = kpi_data
                        except json.JSONDecodeError:
                            pass 

        return {
            "answer": final_answer,
            "charts": list(chart_dict.values()),
            "kpis": list(kpi_dict.values())
        }
    except Exception as e:
        # If it crashes, this prints the EXACT reason to your terminal
        print("\n" + "="*50)
        print(f"🔥 FATAL AGENT ERROR: {str(e)}")
        raise HTTPException(status_code=500, detail=f"Agent Error: {str(e)}")

@router.post("/transcribe")
async def transcribe_audio(audio: UploadFile = File(...), current_user: dict = Depends(get_current_user)):
    try:
        groq_api_key = os.getenv("GROQ_API_KEY")
        if not groq_api_key:
            raise HTTPException(status_code=500, detail="GROQ_API_KEY is not configured")
            
        print("🎤 Forwarding audio to Groq Whisper Model: whisper-large-v3-turbo")
        
        contents = await audio.read()
        client = Groq(api_key=groq_api_key)
        
        # Audio file format constraint for Groq expects an extension string
        filename = audio.filename if audio.filename else "recording.wav"
        if not filename.endswith(('flac', 'mp3', 'mp4', 'mpeg', 'mpga', 'm4a', 'ogg', 'wav', 'webm')):
            filename += ".wav"
            
        transcription = client.audio.transcriptions.create(
            file=(filename, contents),
            model="whisper-large-v3-turbo",
            response_format="json",
        )
        
        return {"text": transcription.text}
    except Exception as e:
        print(f"❌ Transcription error: {str(e)}")
        raise HTTPException(status_code=500, detail=f"Transcription failed: {str(e)}")