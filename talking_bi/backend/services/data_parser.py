import pandas as pd
import io
import sqlite3
import os

def extract_csv_schema(file_bytes: bytes, filename: str, file_id: str) -> dict:
    try:
        # Read the raw bytes into Pandas
        df = pd.read_csv(io.BytesIO(file_bytes))
        
        # 1. ENFORCE ABSOLUTE PATHING
        # This guarantees it always looks for the talking_bi/backend/uploads folder
        # 1. ENFORCE ABSOLUTE PATHING
        current_dir = os.path.dirname(os.path.abspath(__file__)) 
        backend_dir = os.path.dirname(current_dir) 
        upload_dir = os.path.join(backend_dir, "uploads")
        
        os.makedirs(upload_dir, exist_ok=True)
        
        # 2. Create the SQL database
        db_path = os.path.join(upload_dir, f"{file_id}.db")
        
        # --- ADD THESE 3 LINES RIGHT HERE ---
        print("\n" + "="*50)
        print(f"🛑 DEBUG: ATTEMPTING TO SAVE SQLITE DB AT:")
        print(f"👉 {db_path}")
        print("="*50 + "\n")
        
        conn = sqlite3.connect(db_path)        
        # 3. Load the data
        df.to_sql('data', conn, if_exists='replace', index=False)
        conn.close()
        
        # Extract schema
        columns = df.columns.tolist()
        dtypes = df.dtypes.astype(str).to_dict()
        sample_data = df.head(3).to_markdown()
        
        return {
            "filename": filename,
            "row_count": len(df),
            "columns": columns,
            "data_types": dtypes,
            "sample_data_markdown": sample_data,
            "db_path": db_path 
        }
    except Exception as e:
        return {"error": str(e)}