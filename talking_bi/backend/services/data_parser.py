import sys
if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8')
if hasattr(sys.stderr, 'reconfigure'):
    sys.stderr.reconfigure(encoding='utf-8')

import pandas as pd
import io
import sqlite3
import os
from sqlalchemy import create_engine, inspect, text

def extract_csv_schema(file_bytes: bytes, filename: str, file_id: str) -> dict:
    try:
        # Decode the raw bytes safely to avoid Pandas C-engine charmap encode errors on Windows
        csv_str = file_bytes.decode('utf-8', errors='replace')
        df = pd.read_csv(io.StringIO(csv_str))
        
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
        print(f"[DEBUG] ATTEMPTING TO SAVE SQLITE DB AT:")
        print(f">> {db_path}")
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


def extract_db_schema(connection_string: str, file_id: str, display_name: str = "external_db") -> dict:
    """Connect to an external database via SQLAlchemy connection string,
    dump all tables into a local SQLite file, and return schema info
    compatible with the existing chat pipeline."""
    try:
        current_dir = os.path.dirname(os.path.abspath(__file__))
        backend_dir = os.path.dirname(current_dir)
        upload_dir = os.path.join(backend_dir, "uploads")
        os.makedirs(upload_dir, exist_ok=True)

        db_path = os.path.join(upload_dir, f"{file_id}.db")

        print("\n" + "="*50)
        print(f"[DEBUG] Connecting to external DB: {connection_string[:40]}...")
        print(f">> Local SQLite will be saved at: {db_path}")
        print("="*50 + "\n")

        # Connect to the external database
        external_engine = create_engine(connection_string)
        inspector = inspect(external_engine)
        table_names = inspector.get_table_names()

        if not table_names:
            return {"error": "No tables found in the connected database."}

        # Dump each table into the local SQLite file
        local_conn = sqlite3.connect(db_path)
        all_columns = []
        all_dtypes = {}
        sample_data_parts = []
        total_rows = 0

        with external_engine.connect() as ext_conn:
            for table in table_names:
                df = pd.read_sql_table(table, ext_conn)
                df.to_sql(table, local_conn, if_exists='replace', index=False)

                all_columns.extend([f"{table}.{col}" for col in df.columns.tolist()])
                for col, dtype in df.dtypes.astype(str).to_dict().items():
                    all_dtypes[f"{table}.{col}"] = dtype
                total_rows += len(df)
                sample_data_parts.append(f"### Table: {table}\n{df.head(3).to_markdown()}")

        local_conn.close()

        # Use the first table's column list as the primary schema reference
        # (agent receives full schema_info as JSON so it can reason over all tables)
        return {
            "filename": display_name,
            "row_count": total_rows,
            "columns": all_columns,
            "data_types": all_dtypes,
            "tables": table_names,
            "sample_data_markdown": "\n\n".join(sample_data_parts),
            "db_path": db_path
        }
    except Exception as e:
        return {"error": str(e)}