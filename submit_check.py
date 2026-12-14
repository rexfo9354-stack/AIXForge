import json
import requests

COMFY = "http://127.0.0.1:8188"

with open(r"d:\AIUEBridge_Build\空位完整工作流_prompt_v2.json", 'r', encoding='utf-8') as f:
    data = json.load(f)

try:
    resp = requests.post(f"{COMFY}/prompt", json=data, timeout=120)
    print(f"Status: {resp.status_code}")
    print(resp.text[:2000])
except Exception as e:
    print(f"Error: {e}")
