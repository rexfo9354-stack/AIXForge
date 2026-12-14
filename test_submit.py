"""Submit test workflow - SIMPLIFIED, single image."""
import json
import urllib.request
import urllib.error

COMFY_URL = "http://127.0.0.1:8188"

# Simplified: one LoadImage -> KlingOmniProImageToVideoNode -> SaveVideo
workflow = {
    "1": {
        "class_type": "LoadImage",
        "inputs": {
            "image": "bride.png"
        }
    },
    "10": {
        "class_type": "KlingOmniProImageToVideoNode",
        "inputs": {
            "model_name": "kling-v3-omni",
            "prompt": "A cinematic wedding scene. Chinese bride in red wedding dress with golden floral crown, groom in dark navy suit with wine red tie and red rose boutonniere. Empty golden banquet chair with white rose bouquet. Warm chandelier lighting. Blurred guests. Camera slowly pushes in toward empty chair. No text on any surface.",
            "aspect_ratio": "16:9",
            "duration": 5,
            "reference_images": ["1", 0],
            "resolution": "720p",
            "storyboards": {"key": "disabled", "inputs": {}},
            "generate_audio": False,
            "seed": 42
        }
    },
    "11": {
        "class_type": "SaveVideo",
        "inputs": {
            "video": ["10", 0],
            "filename_prefix": "Scene1_Test",
            "format": {"key": "mp4", "inputs": {}},
            "codec": {"key": "h264", "inputs": {"preset": "medium"}}
        }
    }
}

payload = {"prompt": workflow, "client_id": "test_client"}
data = json.dumps(payload).encode('utf-8')

print("Submitting simplified workflow...")
print(f"Nodes: {list(workflow.keys())}")
print(f"ref_images link: {workflow['10']['inputs']['reference_images']}")

req = urllib.request.Request(
    f"{COMFY_URL}/prompt",
    data=data,
    headers={'Content-Type': 'application/json'}
)

try:
    with urllib.request.urlopen(req, timeout=30) as resp:
        result = json.loads(resp.read())
        print("SUCCESS!")
        print(json.dumps(result, indent=2))
except urllib.error.HTTPError as e:
    print(f"HTTP Error {e.code}: {e.reason}")
    body = e.read().decode('utf-8')
    print(f"Response:\n{body}")
except Exception as e:
    print(f"Error: {e}")
