"""修正并提交 MiniMax H3 五段式工作流到 ComfyUI (E:\comfyUI\ComfyUI)."""
import json
import urllib.request
import urllib.error
import random
import os

COMFY_URL = "http://127.0.0.1:8188"

# Load the original workflow from D drive
WF_PATH = r"D:\软件\AIUEBridge_SingleWorkstation\AIUEBridge\ComfyUI-master\user\default\workflows\空位_四十秒_五段式H3_16x9.json"

with open(WF_PATH, 'r', encoding='utf-8') as f:
    frontend_wf = json.load(f)

print("=== 读取现成工作流 ===")
print(f"节点数: {len(frontend_wf['nodes'])}")

# ============================================================
# 关键：把 UNETLoader 从 fl2va 改成 ref2va
# 因为 MiniMaxH3ReferenceToVideo 需要 ref2va 模型
# ============================================================
for node in frontend_wf['nodes']:
    if node['id'] == 2 and node['type'] == 'UNETLoader':
        print(f"\n修正 UNETLoader [{node['id']}]:")
        print(f"  原: {node['widgets_values'][0]}")
        node['widgets_values'][0] = r"MiniMax\minimax_h3_ref2va_pruned_int8_convrot.safetensors"
        print(f"  新: {node['widgets_values'][0]}")
        node['title'] = "UNET (H3 ref2va int8) ⭐"
        break

# Also add reference images (our 4 uploads) to the workflow as additional LoadImage nodes
# for potential use in scene generation

# Save corrected frontend workflow
out_path = r"d:\AIUEBridge_Build\空位_四十秒_五段式H3_16x9_corrected.json"
with open(out_path, 'w', encoding='utf-8') as f:
    json.dump(frontend_wf, f, indent=2, ensure_ascii=False)
print(f"\n✅ 修正后的前端工作流已保存: {out_path}")

# ============================================================
# 现在构建 prompt API 格式
# 先把 frontend 格式转成 prompt 格式
# ============================================================
print("\n=== 构建 Prompt API 格式 ===")

prompt_wf = {}
for node in frontend_wf['nodes']:
    nid = str(node['id'])
    prompt_node = {
        "class_type": node['type'],
        "inputs": {}
    }
    
    # Get input names from object_info
    try:
        req = urllib.request.Request(f"{COMFY_URL}/object_info/{node['type']}")
        with urllib.request.urlopen(req, timeout=10) as resp:
            info = json.loads(resp.read())
            node_info = info.get(node['type'], {})
            input_defs = {}
            if 'input' in node_info:
                input_defs = node_info['input'].get('required', {}) or {}
                input_defs.update(node_info['input'].get('optional', {}) or {})
            
            # Map widgets_values to inputs
            if node['widgets_values']:
                widget_idx = 0
                for input_name, input_type in input_defs.items():
                    if widget_idx < len(node['widgets_values']):
                        val = node['widgets_values'][widget_idx]
                        # Handle special types
                        if isinstance(val, (list, dict)) and 'COMFY_DYNAMICCOMBO' in str(input_type):
                            # Already correct format
                            prompt_node['inputs'][input_name] = val
                        elif isinstance(val, (list, dict)):
                            prompt_node['inputs'][input_name] = val
                        else:
                            prompt_node['inputs'][input_name] = val
                        widget_idx += 1
            
            # Handle links - convert link format
            if 'outputs' in node:
                pass  # outputs handled by links below
    except Exception as e:
        print(f"  ⚠️ {node['type']} [{nid}]: {e}")
    
    # Now add links
    for link in frontend_wf.get('links', []):
        link_id, from_id, from_slot, to_id, to_slot, _ = link
        if str(to_id) == nid:
            # This node receives from another
            # Need to find the input name for this slot
            try:
                req2 = urllib.request.Request(f"{COMFY_URL}/object_info/{node['type']}")
                with urllib.request.urlopen(req2, timeout=10) as resp2:
                    info2 = json.loads(resp2.read())
                    input_defs2 = info2.get(node['type'], {}).get('input', {})
                    required = input_defs2.get('required', {}) or {}
                    optional = input_defs2.get('optional', {}) or {}
                    all_inputs = {**required, **optional}
                    
                    # Find input at slot index
                    input_names = list(all_inputs.keys())
                    if to_slot < len(input_names):
                        input_name = input_names[to_slot]
                        prompt_node['inputs'][input_name] = [str(from_id), from_slot]
            except Exception as e:
                pass
    
    prompt_wf[nid] = prompt_node

# Save prompt workflow
prompt_path = r"d:\AIUEBridge_Build\空位_四十秒_五段式H3_16x9_prompt.json"
with open(prompt_path, 'w', encoding='utf-8') as f:
    json.dump({"prompt": prompt_wf}, f, indent=2, ensure_ascii=False)
print(f"✅ Prompt API 工作流已保存: {prompt_path}")

# Validate key nodes
print("\n=== 验证关键节点 ===")
for nid, node in prompt_wf.items():
    if node['class_type'] in ['UNETLoader', 'MiniMaxH3ReferenceToVideo', 'SaveVideo']:
        print(f"  [{nid}] {node['class_type']}")
        for iname, ival in node['inputs'].items():
            ival_str = str(ival)[:80]
            print(f"    {iname}: {ival_str}")

# Submit to ComfyUI (just first scene to test)
print("\n=== 提交测试（仅第 1 段）===")
# Actually let's first just test one MiniMaxH3ReferenceToVideo node

# Test submit a simple workflow with just scene 1
test_wf = {
    "1": {
        "class_type": "UNETLoader",
        "inputs": {
            "unet_name": r"MiniMax\minimax_h3_ref2va_pruned_int8_convrot.safetensors",
            "weight_dtype": "default"
        }
    },
    "2": {
        "class_type": "LoraLoaderModelOnly",
        "inputs": {
            "model": ["1", 0],
            "lora_name": "minimax_h3_fl2v_turbo_8step_v1.0_comfyui_bf16.safetensors",
            "strength_model": 0.75
        }
    },
    "3": {
        "class_type": "CLIPLoader",
        "inputs": {
            "clip_name": "qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors",
            "type": "minimax",
            "device": "default"
        }
    },
    "4": {
        "class_type": "VAELoader",
        "inputs": {
            "vae_name": r"MiniMax\minimax_h3_video_vae_fp16.safetensors"
        }
    },
    "5": {
        "class_type": "MiniMaxH3ReferenceToVideo",
        "inputs": {
            "prompt": "测试视频生成，一个空的金色椅子",
            "ref_image_0": "kongwei_scenes/shot1_start.png",
            "ref_image_1": "kongwei_scenes/shot1_end.png",
            "width": 864,
            "height": 480,
            "length": 192,
            "subject_match": "match",
            "model": ["2", 0],
            "clip": ["3", 0],
            "vae": ["4", 0]
        }
    },
    "6": {
        "class_type": "KSampler",
        "inputs": {
            "seed": random.randint(1, 999999),
            "steps": 8,
            "cfg": 1.0,
            "sampler_name": "euler",
            "scheduler": "simple",
            "denoise": 1.0,
            "model": ["5", 0],
            "positive": ["5", 1],
            "negative": ["5", 2],
            "latent_image": ["5", 3]
        }
    },
    "7": {
        "class_type": "VAEDecode",
        "inputs": {
            "samples": ["6", 0],
            "vae": ["4", 0]
        }
    },
    "8": {
        "class_type": "SaveVideo",
        "inputs": {
            "video": ["7", 0],
            "filename_prefix": "MiniMaxH3_Test",
            "format": {"key": "mp4", "inputs": {}},
            "codec": {"key": "h264", "inputs": {"preset": "medium"}}
        }
    }
}

payload = {"prompt": test_wf, "client_id": "wedding_drama"}
data = json.dumps(payload).encode('utf-8')
req = urllib.request.Request(f"{COMFY_URL}/prompt", data=data, headers={'Content-Type': 'application/json'})

try:
    with urllib.request.urlopen(req, timeout=60) as resp:
        result = json.loads(resp.read())
        print(f"✅ 测试提交成功! prompt_id: {result.get('prompt_id', 'N/A')}")
        print(f"   队列位置: #{result.get('number', 'N/A')}")
except urllib.error.HTTPError as e:
    body = e.read().decode('utf-8')[:500]
    print(f"❌ 测试提交失败 HTTP{e.code}:")
    print(f"   {body}")
except Exception as e:
    print(f"❌ 测试提交失败: {e}")

print("\n💡 在 ComfyUI Web UI 打开已保存的工作流文件即可运行全部 5 段")
print(f"💡 或者等上面的测试完成后再提交完整工作流")
