"""最终版：正确处理所有特殊节点的完整工作流提交."""
import json
import requests

COMFY = "http://127.0.0.1:8188"

# 之前的 v2 版本只差两个节点有问题
# 让我直接修正它们：
# 1. ComfyMathExpression 需要 expression 字符串 + COMFY_AUTOGROW_V3 的 values.a
# 2. LoadImage widgets 应该是 [filename, image_type]

with open(r"d:\AIUEBridge_Build\空位完整工作流_prompt_v2.json", 'r', encoding='utf-8') as f:
    data = json.load(f)

PROMPT = data["prompt"]

# 1. 移除 Note 节点
if "9000" in PROMPT:
    del PROMPT["9000"]

# 2. 修正 ComfyMathExpression (节点 9)
if "9" in PROMPT:
    print(f"ComfyMathExpression 当前: {PROMPT['9']['inputs']}")
    # expression 应该是 widget_values 里的字符串
    PROMPT["9"]["inputs"] = {
        "expression": "max(5,round(a*24))+(5-(max(5, round(a * 24))%17))%17",
        "values": [["8", 0]]  # values.a = PrimitiveFloat(8) 输出
    }
    print(f"修正后: {PROMPT['9']['inputs']}")

# 3. 检查所有 LoadImage 节点
for nid in ["1010", "1011", "2010", "2011", "3010", "3011", "4010", "4011", "5010", "5011"]:
    if nid in PROMPT:
        node = PROMPT[nid]
        print(f"LoadImage [{nid}]: {node['inputs']}")
        # LoadImage 只需要 image: filename
        node["inputs"] = {"image": node["inputs"]["image"]}

# 4. 检查所有 CreateVideo 和 SaveVideo
for nid in ["1020", "2020", "3020", "4020", "5020"]:
    if nid in PROMPT:
        PROMPT[nid]["inputs"].update({"fps": 24})

for nid in ["1021", "2021", "3021", "4021", "5021"]:
    if nid in PROMPT:
        PROMPT[nid]["inputs"].update({
            "filename_prefix": PROMPT[nid]["inputs"].get("filename_prefix", "空位40s/段" + nid[0]),
            "format": {"key": "mp4", "inputs": {}},
            "codec": {"key": "h264", "inputs": {"preset": "medium"}}
        })

# 5. 检查 RandomNoise 节点 seed 格式
for nid in PROMPT:
    if PROMPT[nid]["class_type"] == "RandomNoise":
        PROMPT[nid]["inputs"]["noise_seed"] = 12345

# 保存修正版
with open(r"d:\AIUEBridge_Build\空位完整工作流_prompt_v4.json", 'w', encoding='utf-8') as f:
    json.dump({"prompt": PROMPT}, f, indent=2, ensure_ascii=False)

print(f"\n最终节点数: {len(PROMPT)}")

# 提交
try:
    payload = {"prompt": PROMPT, "client_id": "wedding_drama_final"}
    resp = requests.post(f"{COMFY}/prompt", json=payload, timeout=120)
    print(f"\nStatus: {resp.status_code}")
    result = resp.json()
    if resp.status_code == 200:
        print(f"🎉🎉🎉 完整五段式工作流提交成功!")
        print(f"   prompt_id: {result.get('prompt_id')}")
        print(f"   队列位置: #{result.get('number')}")
        print("\n   💡 5 段 × 8 秒 = 40 秒视频开始生成!")
        print("   💡 查看进度: http://127.0.0.1:8188/")
        print("   💡 输出: ComfyUI/output/空位40s/段1-5.mp4")
    else:
        print(f"❌ 失败")
        errors = result.get('node_errors', {})
        if errors:
            for nid, err in list(errors.items())[:8]:
                msgs = [e['message'][:80] for e in err.get('errors', [])]
                print(f"   [{nid}] {PROMPT.get(nid, {}).get('class_type', '?')}: {msgs}")
        else:
            print(f"   无节点错误: {result.get('error', {})}")
except Exception as e:
    print(f"Error: {e}")
