"""快速修正 VAEDecodeAudio 输出索引 - 重新提交."""
import json
import requests
import random

COMFY = "http://127.0.0.1:8188"

# 读取上一个版本
with open(r"d:\AIUEBridge_Build\完整五段式工作流.json", 'r', encoding='utf-8') as f:
    data = json.load(f)

PROMPT = data["prompt"]

# 修正所有 VAEDecodeAudio - 应该用 SamplerCustomAdvanced 的 output index 0
# 而不是 2
for scene_idx in range(1, 6):
    base = scene_idx * 1000
    audio_decode_id = f"{base+19}"
    sampler_id = f"{base+17}"
    if audio_decode_id in PROMPT:
        old = PROMPT[audio_decode_id]["inputs"]["samples"]
        PROMPT[audio_decode_id]["inputs"]["samples"] = [sampler_id, 0]  # 改 2 -> 0
        print(f"修正 [{audio_decode_id}]: {old} -> [{sampler_id}, 0]")

# 保存
with open(r"d:\AIUEBridge_Build\完整五段式工作流_v2.json", 'w', encoding='utf-8') as f:
    json.dump({"prompt": PROMPT}, f, indent=2, ensure_ascii=False)

# 提交
print(f"\n=== 提交 ===")
try:
    payload = {"prompt": PROMPT, "client_id": "wedding_drama_v2"}
    resp = requests.post(f"{COMFY}/prompt", json=payload, timeout=120)
    print(f"Status: {resp.status_code}")
    result = resp.json()
    if resp.status_code == 200:
        print(f"🎉🎉🎉 成功!")
        print(f"   prompt_id: {result.get('prompt_id')}")
        print(f"   队列位置: #{result.get('number')}")
        print("\n   💡 5 段 MiniMax H3 视频开始生成!")
        print("   💡 进度: http://127.0.0.1:8188/")
        print("   💡 输出: ComfyUI/output/空位40s/段1-5.mp4")
    else:
        errors = result.get('node_errors', {})
        print(f"❌ 失败 - {len(errors)} 个错误")
        for nid, err in list(errors.items())[:5]:
            msgs = [e['message'][:120] for e in err.get('errors', [])]
            print(f"  [{nid}] {PROMPT.get(nid, {}).get('class_type', '?')}: {msgs}")
except Exception as e:
    print(f"Error: {e}")
