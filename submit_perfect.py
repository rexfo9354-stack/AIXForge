"""完整正确格式的五段式 MiniMax H3 工作流 - 基于成功模板."""
import json
import requests
import random

COMFY = "http://127.0.0.1:8188"

# ============================================================
# 共用节点（所有 5 段共享）
# ============================================================
SHARED = {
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
    "7": {
        "class_type": "ResolutionSelector",
        "inputs": {
            "aspect_ratio": "16:9 (Widescreen)",
            "megapixels": 0.4,
            "multiple": 32
        }
    },
    "8": {
        "class_type": "PrimitiveFloat",
        "inputs": {
            "value": 8.0  # 每段 8 秒
        }
    },
    "9": {
        "class_type": "ComfyMathExpression",
        "inputs": {
            "expression": "max(5,round(a*24))+(5-(max(5, round(a * 24))%17))%17",
            "values.a": ["8", 0]
        }
    },
    "SAMPLER": {
        "class_type": "KSamplerSelect",
        "inputs": {"sampler_name": "res_multistep"}
    }
}

# ============================================================
# 每段的提示词
# ============================================================
SCENE_PROMPTS = [
    # Scene 1: 空位 (0-8s)
    """subject_definitions:
<Subject 1> is the bride, a Chinese woman in her late twenties wearing a red Chinese wedding dress with intricate gold embroidery and a golden floral crown, red lips, eyes slightly lowered with gentle sadness; her manner is gentle and restrained.
<Subject 2> is the groom, a Chinese man in his late twenties wearing a dark navy blue suit with wine red tie and a red rose boutonniere, smiling slightly with lips closed.
<Subject 3> is the empty golden Chiavari banquet chair with large bouquet of white roses draped over the backrest.

scenes:
<scene> at a luxurious Chinese wedding banquet hall, main table covered with rich red tablecloth, warm glowing chandelier lighting hanging from high ceiling, blurred guests in formal attire at background tables. Medium shot at start showing both <Subject 1> and <Subject 2> sitting together, then camera slowly pushes in toward <Subject 3>, ending tight on the white roses and phone stand. Cinematic lighting, shallow depth of field, elegant emotional atmosphere. No text, no phone screen content.""",
    
    # Scene 2: 拨号 (8-16s)  
    """subject_definitions:
<Subject 1> is the bride, a Chinese woman in her late twenties wearing a red Chinese wedding dress with gold embroidery and a golden floral crown, eyes slightly reddened on the verge of tears.
<Subject 2> is the groom, a Chinese man in dark navy blue suit with wine red tie, his hand gently covering hers from the side.

scenes:
<scene> at the wedding banquet, extreme close-up side profile of <Subject 1>, background completely blurred in bokeh. She picks up a smartphone with trembling fingers. Phone screen lights up casting soft blue glow on her cheek. <Subject 2>'s hand reaches in and covers hers, nodding softly behind her. Her thumb hovers then presses dial button. Warm soft side lighting, cinematic shallow depth of field, intimate emotional tension. No text on phone screen.""",
    
    # Scene 3: 等待 (16-24s)
    """subject_definitions:
<Subject 1> is the empty golden Chiavari banquet chair with white rose bouquet draped over backrest.
<Subject 2> is the bride's red wedding dress hem, only visible at the very bottom edge of frame.

scenes:
<scene> at the wedding banquet, low angle close-up of <Subject 1>. A simple phone stand in front with smartphone resting - the phone vibrates slightly causing white rose petals to tremble. At the very bottom edge, a small glimpse of <Subject 2> catches warm light. Camera slightly shifts then settles on white roses and vibrating phone. Warm soft golden lighting. Quiet, suspenseful, anticipatory atmosphere. No faces visible except red dress edge. No text on phone screen.""",
    
    # Scene 4: 留言 (24-32s)
    """subject_definitions:
<Subject 1> is the bride, a Chinese woman in her late twenties wearing a red Chinese wedding dress with gold embroidery and golden floral crown, seen in profile.
<Subject 2> is the groom, a Chinese man in dark navy blue suit with wine red tie.

scenes:
<scene> close-up side profile of <Subject 1> at wedding banquet. She presses smartphone firmly to her ear with one hand. Phone screen light illuminates half her face. At first eyes calm and hopeful, then suddenly they widen with shock. Tears silently slide down her cheek one by one. She presses her other hand firmly to her mouth to suppress sobs. From right edge, <Subject 2> gently leans in toward her, reaching his hand to grip the back of the empty golden chair. Warm soft glowing cinematic lighting. Camera slowly pushes in. Emotional breakdown, restrained grief. No text on phone screen.""",
    
    # Scene 5: 敬酒 (32-40s)
    """subject_definitions:
<Subject 1> is the bride, a Chinese woman wearing red Chinese wedding dress with golden floral crown, eyes still wet but calm.
<Subject 2> is the groom, a Chinese man in dark navy blue suit with wine red tie and red rose boutonniere.
<Subject 3> is the empty golden Chiavari banquet chair with white rose bouquet.

scenes:
<scene> at wedding banquet. <Subject 1> gently places smartphone down on <Subject 3> next to white roses. <Subject 1> and <Subject 2> both raise crystal champagne glasses together in toast. They bow heads slightly toward <Subject 3>. Warm soft spotlight focuses on <Subject 3> creating gentle glow. Blurred guests in background rise to feet raising glasses. Camera slowly pulls back from medium close-up to wider shot. Entire image gradually fades to pure white at end. Reverent, gentle, hopeful. No text anywhere."""
]

# ============================================================
# 构建每段的节点
# ============================================================
def build_scene(scene_idx):
    """Build nodes for one scene (1-5)."""
    base = scene_idx * 1000  # 1000, 2000, ... 5000
    nodes = {}
    
    # LoadImage nodes - reference images
    nodes[f"{base+10}"] = {
        "class_type": "LoadImage",
        "inputs": {"image": f"kongwei_scenes/shot{scene_idx}_start.png"}
    }
    nodes[f"{base+11}"] = {
        "class_type": "LoadImage", 
        "inputs": {"image": f"kongwei_scenes/shot{scene_idx}_end.png"}
    }
    
    # MiniMaxH3ReferenceToVideo
    nodes[f"{base+12}"] = {
        "class_type": "MiniMaxH3ReferenceToVideo",
        "inputs": {
            "prompt": SCENE_PROMPTS[scene_idx - 1],
            "width": ["7", 0],
            "height": ["7", 1],
            "length": ["9", 1],
            "ref_image_size": "match",
            "clip": ["4", 0],
            "vae": ["5", 0],
            "audio_vae": ["6", 0],
            "ref_images.ref_image_0": [f"{base+10}", 0],
            "ref_images.ref_image_1": [f"{base+11}", 0]
        }
    }
    
    # RandomNoise
    nodes[f"{base+13}"] = {
        "class_type": "RandomNoise",
        "inputs": {"noise_seed": random.randint(1, 999999)}
    }
    
    # BasicGuider
    nodes[f"{base+14}"] = {
        "class_type": "BasicGuider",
        "inputs": {
            "model": ["3", 0],
            "conditioning": [f"{base+12}", 0]
        }
    }
    
    # KSamplerSelect - 用共用节点
    # BasicScheduler
    nodes[f"{base+16}"] = {
        "class_type": "BasicScheduler",
        "inputs": {
            "scheduler": "simple",
            "steps": 8,
            "denoise": 1.0,
            "model": ["2", 0]
        }
    }
    
    # SamplerCustomAdvanced
    nodes[f"{base+17}"] = {
        "class_type": "SamplerCustomAdvanced",
        "inputs": {
            "noise": [f"{base+13}", 0],
            "guider": [f"{base+14}", 0],
            "sampler": ["SAMPLER", 0],
            "sigmas": [f"{base+16}", 0],
            "latent_image": [f"{base+12}", 1]
        }
    }
    
    # VAEDecode
    nodes[f"{base+18}"] = {
        "class_type": "VAEDecode",
        "inputs": {
            "samples": [f"{base+17}", 0],
            "vae": ["5", 0]
        }
    }
    
    # VAEDecodeAudio
    nodes[f"{base+19}"] = {
        "class_type": "VAEDecodeAudio",
        "inputs": {
            "samples": [f"{base+17}", 2],
            "vae": ["6", 0]
        }
    }
    
    # CreateVideo
    nodes[f"{base+20}"] = {
        "class_type": "CreateVideo",
        "inputs": {
            "fps": 24.0,
            "bit_depth": 8,
            "color_space": "sRGB",
            "codec": "none",
            "images": [f"{base+18}", 0],
            "audio": [f"{base+19}", 0]
        }
    }
    
    # SaveVideo
    nodes[f"{base+21}"] = {
        "class_type": "SaveVideo",
        "inputs": {
            "filename_prefix": f"空位40s/段{scene_idx}",
            "format": "auto",
            "codec": "auto",
            "video": [f"{base+20}", 0]
        }
    }
    
    return nodes

# ============================================================
# 构建完整工作流
# ============================================================
PROMPT = {}

# 添加共用节点
for k, v in SHARED.items():
    PROMPT[k] = v

# 添加 SamplerSelect
PROMPT["SAMPLER"] = SHARED["SAMPLER"]
del PROMPT["SAMPLER"]  # 去掉，因为已经在 SHARED 里了（key 冲突）
PROMPT["SAMPLER_K"] = SHARED["SAMPLER"]
# 修正 SamplerCustomAdvanced 的引用
for scene_idx in range(1, 6):
    base = scene_idx * 1000
    nodes = build_scene(scene_idx)
    # Fix sampler reference
    nodes[f"{base+17}"]["inputs"]["sampler"] = ["SAMPLER_K", 0]
    PROMPT.update(nodes)

print(f"完整节点数: {len(PROMPT)}")

# 验证关键节点
print("\n=== 关键节点验证 ===")
for nid in ["2", "3", "4", "5", "6", "7", "8", "9", "SAMPLER_K"]:
    if nid in PROMPT:
        print(f"  [{nid}] {PROMPT[nid]['class_type']}: {list(PROMPT[nid]['inputs'].keys())}")

for scene_idx in range(1, 2):
    base = scene_idx * 1000
    print(f"\n=== 第 {scene_idx} 段 ===")
    for nid in [f"{base+10}", f"{base+12}", f"{base+17}", f"{base+20}", f"{base+21}"]:
        if nid in PROMPT:
            print(f"  [{nid}] {PROMPT[nid]['class_type']}")

# 保存
with open(r"d:\AIUEBridge_Build\完整五段式工作流.json", 'w', encoding='utf-8') as f:
    json.dump({"prompt": PROMPT}, f, indent=2, ensure_ascii=False)

# 提交
print(f"\n=== 提交到 ComfyUI ===")
try:
    payload = {"prompt": PROMPT, "client_id": "wedding_drama"}
    resp = requests.post(f"{COMFY}/prompt", json=payload, timeout=120)
    print(f"Status: {resp.status_code}")
    result = resp.json()
    if resp.status_code == 200:
        print(f"🎉🎉🎉 完整五段式工作流提交成功!")
        print(f"   prompt_id: {result.get('prompt_id')}")
        print(f"   队列位置: #{result.get('number')}")
        print("\n" + "=" * 60)
        print("   5 段 × 8 秒 = 40 秒视频开始生成!")
        print("   查看进度: http://127.0.0.1:8188/")
        print("   输出目录: ComfyUI/output/空位40s/")
        print("=" * 60)
    else:
        errors = result.get('node_errors', {})
        print(f"❌ 失败 - {len(errors)} 个节点错误")
        for nid, err in list(errors.items())[:8]:
            msgs = [e['message'][:100] for e in err.get('errors', [])]
            print(f"  [{nid}] {PROMPT.get(nid, {}).get('class_type', '?')}: {msgs}")
        if not errors:
            print(f"  Error: {result.get('error', {}).get('message', '')}")
except Exception as e:
    print(f"Error: {e}")
