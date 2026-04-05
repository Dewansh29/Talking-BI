from fastapi import APIRouter, UploadFile, File, HTTPException
from pydantic import BaseModel
from backend.services.data_parser import extract_csv_schema
from backend.agents.data_agent import talking_bi_app
from langchain_core.messages import HumanMessage
import uuid
import os
import json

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

@router.post("/upload-csv")
async def upload_csv(file: UploadFile = File(...)):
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

@router.post("/chat")
async def chat_with_data(request: ChatRequest):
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
        print("="*50 + "\n")
        raise HTTPException(status_code=500, detail=f"Agent Error: {str(e)}")