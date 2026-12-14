import json
import requests

COMFY = "http://127.0.0.1:8188"

with open(r"d:\AIUEBridge_Build\空位完整工作流_prompt_v2.json", 'r', encoding='utf-8') as f:
    data = json.load(f)

# Remove Note node (id 9000)
if "9000" in data["prompt"]:
    del data["prompt"]["9000"]
    print("✅ 已移除 Note 节点 9000")

# 再次检查其他可能有问题的节点
for nid, node in list(data["prompt"].items()):
    ct = node["class_type"]
    try:
        resp = requests.get(f"{COMFY}/object_info/{ct}", timeout=3)
        if resp.status_code != 200 or ct not in resp.json():
            print(f"⚠️ 节点类型不存在: [{nid}] {ct}")
            del data["prompt"][nid]
    except:
        print(f"⚠️ 无法检查: [{nid}] {ct}")

# 保存修正版
with open(r"d:\AIUEBridge_Build\空位完整工作流_prompt_v3.json", 'w', encoding='utf-8') as f:
    json.dump(data, f, indent=2, ensure_ascii=False)

print(f"\n最终节点数: {len(data['prompt'])}")

# 提交
try:
    resp = requests.post(f"{COMFY}/prompt", json=data, timeout=120)
    print(f"\nStatus: {resp.status_code}")
    result = resp.json()
    if resp.status_code == 200:
        print(f"🎉 成功! prompt_id: {result.get('prompt_id')}")
        print(f"   队列位置: #{result.get('number')}")
        print("\n💡 5 段 × 8 秒 = 40 秒视频即将开始生成!")
        print("   查看进度: http://127.0.0.1:8188/")
        print("   输出位置: ComfyUI/output/空位40s/")
    else:
        print(f"❌ 失败: {resp.text[:500]}")
except Exception as e:
    print(f"Error: {e}")
