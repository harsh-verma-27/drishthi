import time
import sys
import os
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))
from app import create_app

app = create_app()
with app.app_context():
    client = app.test_client()
    
    print("--- FIRST CALL ---")
    start1 = time.time()
    resp1 = client.post('/api/surveys/1/analyze')
    end1 = time.time()
    data1 = resp1.get_json()
    print(f"Time: {end1 - start1:.2f}s")
    print(f"Message: {data1.get('message')}")
    
    print("--- SECOND CALL ---")
    start2 = time.time()
    resp2 = client.post('/api/surveys/1/analyze')
    end2 = time.time()
    data2 = resp2.get_json()
    print(f"Time: {end2 - start2:.2f}s")
    print(f"Message: {data2.get('message')}")
