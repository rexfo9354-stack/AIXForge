"""直接提交现成的 MiniMax H3 五段式工作流到 ComfyUI API."""
import json
import requests
import time

COMFY = "http://127.0.0.1:8188"

# 先看看 E 盘现有的 MiniMax H3 工作流的 prompt 格式
# 我们直接读取现成工作流的前端 JSON，然后转换成正确的 prompt 格式

# 让我先看看一个已知能跑的 H3 工作流
WF_PATH = r"D:\软件\AIUEBridge_SingleWorkstation\AIUEBridge\ComfyUI-master\user\default\workflows\空位_四十秒_五段式H3_16x9.json"

# 用 requests.post 直接提交前端格式的工作流（ComfyUI 前端会自己转换）
# 实际上我们需要用 /prompt 端点

# 最简单的方式：让我直接提交一个简化版的单段工作流
# 使用所有正确的模型路径

PROMPT = {
    # ============ 共用节点 ============
    "2": {
        "class_type": "UNETLoader",
        "inputs": {
            "unet_name": r"MiniMax\minimax_h3_fl2va_pruned_int8_convrot.safetensors",
            "weight_dtype": "default"
        }
    },
    "3": {
        "class_type": "LoraLoaderModelOnly",
        "inputs": {
            "model": ["2", 0],
            "lora_name": "minimax_h3_fl2v_turbo_8step_v1.0_comfyui_bf16.safetensors",
            "strength_model": 0.75
        }
    },
    "4": {
        "class_type": "CLIPLoader",
        "inputs": {
            "clip_name": "qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors",
            "type": "minimax",
            "device": "default"
        }
    },
    "5": {
        "class_type": "VAELoader",
        "inputs": {
            "vae_name": r"MiniMax\minimax_h3_video_vae_fp16.safetensors"
        }
    },
    "6": {
        "class_type": "VAELoader",
        "inputs": {
            "vae_name": r"MiniMax\minimax_h3_audio_vae_fp32.safetensors"
        }
    },
    
    # ============ 第 1 段 ============
    "1010": {
        "class_type": "LoadImage",
        "inputs": {"image": "kongwei_scenes/shot1_start.png"}
    },
    "1011": {
        "class_type": "LoadImage",
        "inputs": {"image": "kongwei_scenes/shot1_end.png"}
    },
    "1012": {
        "class_type": "MiniMaxH3ReferenceToVideo",
        "inputs": {
            "clip": ["4", 0],
            "prompt": """subject_definitions:
<Subject 1> is the bride, a Chinese woman in her late twenties wearing a red Chinese wedding dress with gold embroidery and a gold flower crown, red lips, eyes lowered; her manner is gentle and slightly sad.
<Subject 2> is the groom, a Chinese man in his late twenties wearing a dark navy blue suit with wine red tie and red rose boutonniere, smiling slightly.
<Subject 3> is the empty golden Chiavari banquet chair with white rose bouquet draped over the backrest.

scenes:
<scene 1> at a luxurious Chinese wedding banquet hall, main table with red tablecloth, warm chandelier lighting, blurred guests in background. Camera starts at medium shot showing both <Subject 1> and <Subject 2>, then slowly pushes in toward <Subject 3>. 8 seconds, cinematic, shallow depth of field, no text, no phone screen content.""",
            "width": 864,
            "height": 480,
            "length": 192,
            "ref_image_size": "match",
            "vae": ["5", 0],
            "audio_vae": ["6", 0],
            "ref_images": [["1010", 0], ["1011", 0]]
        }
    },
    "1013": {
        "class_type": "RandomNoise",
        "inputs": {
            "seed": 12345,
            "latent_image": ["1012", 3]
        }
    },
    "1014": {
        "class_type": "BasicGuider",
        "inputs": {
            "model": ["3", 0],
            "positive": ["1012", 1],
            "negative": ["1012", 2]
        }
    },
    "1015": {
        "class_type": "KSamplerSelect",
        "inputs": {"sampler_name": "euler"}
    },
    "1016": {
        "class_type": "BasicScheduler",
        "inputs": {
            "scheduler": "simple",
            "guider": ["1014", 0]
        }
    },
    "1017": {
        "class_type": "SamplerCustomAdvanced",
        "inputs": {
            "noise": ["1013", 0],
            "guider": ["1014", 0],
            "sampler": ["1015", 0],
            "scheduler": ["1016", 0],
            "denoise": 1.0,
            "model": ["3", 0],
            "positive": ["1012", 1],
            "negative": ["1012", 2],
            "latent_image": ["1012", 3]
        }
    },
    "1018": {
        "class_type": "VAEDecode",
        "inputs": {
            "samples": ["1017", 0],
            "vae": ["5", 0]
        }
    },
    "1019": {
        "class_type": "VAEDecodeAudio",
        "inputs": {
            "samples": ["1017", 2],
            "vae": ["6", 0]
        }
    },
    "1020": {
        "class_type": "CreateVideo",
        "inputs": {
            "image": ["1018", 0],
            "audio": ["1019", 0],
            "frame_rate": 24
        }
    },
    "1021": {
        "class_type": "SaveVideo",
        "inputs": {
            "video": ["1020", 0],
            "filename_prefix": "空位40s/段1",
            "format": {"key": "mp4", "inputs": {}},
            "codec": {"key": "h264", "inputs": {"preset": "medium"}}
        }
    }
}

# Submit
payload = {"prompt": PROMPT, "client_id": "wedding_drama"}
resp = requests.post(f"{COMFY}/prompt", json=payload, timeout=60)
print(f"Status: {resp.status_code}")
result = resp.json()
print(json.dumps(result, indent=2, ensure_ascii=False))
