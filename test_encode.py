import warnings
import pandas as pd
import io

try:
    # Emulate sys.stderr having cp1252
    import sys
    sys.stderr.reconfigure(encoding='cp1252')
    
    data = bytes("A,B\n🛑,2\n3,4,5", "utf-8")
    b = io.BytesIO(data)
    df = pd.read_csv(b, on_bad_lines='warn')
    print("read_csv passed")
except Exception as e:
    print(f"Caught Exception type: {type(e)}")
    print(f"Exception message: {e}")
