"""
最可靠方案：直接在 ComfyUI Web UI 里导入现成工作流运行
但先让我试试完整 prompt（包含所有节点）是否能通过 API 提交
"""
import json
import requests
import re

COMFY = "http://127.0.0.1:8188"
WF_PATH = r"D:\软件\AIUEBridge_SingleWorkstation\AIUEBridge\ComfyUI-master\user\default\workflows\空位_四十秒_五段式H3_16x9.json"

with open(WF_PATH, 'r', encoding='utf-8') as f:
    wf = json.load(f)

# 用一个更稳健的映射方式
# 前端工作流里 widget_values 的顺序 = 纯 widget 输入的顺序
# 而 inputs 列表里包含了 widgets + links 混合
# 我们需要按 input_order 来决定哪些是 widget（无 link 的）

link_map = {}
for link in wf['links']:
    link_id, from_n, from_slot, to_n, to_slot, _ = link
    link_map[link_id] = (from_n, from_slot, to_n, to_slot)

def get_node_info(ct):
    try:
        return requests.get(f"{COMFY}/object_info/{ct}", timeout=5).json().get(ct, {})
    except:
        return {}

PROMPT = {}

for node in wf['nodes']:
    nid = str(node['id'])
    ct = node['type']
    prompt_node = {"class_type": ct, "inputs": {}}
    
    info = get_node_info(ct)
    inputs_info = info.get('input', {})
    required = inputs_info.get('required', {}) or {}
    optional = inputs_info.get('optional', {}) or {}
    all_inputs = {**required, **optional}
    input_order = (inputs_info.get('input_order', {}).get('required', []) or []) + \
                  (inputs_info.get('input_order', {}).get('optional', []) or [])
    
    node_inputs_frontend = node.get('inputs', []) or []
    widgets = node.get('widgets_values', []) or []
    
    # 构建一个 dict: frontend input name -> (link or widget_idx)
    widget_idx = 0
    for inp in node_inputs_frontend:
        iname = inp['name']
        link_id = inp.get('link')
        
        if link_id and link_id in link_map:
            from_n, from_slot, _, _ = link_map[link_id]
            prompt_node['inputs'][iname] = [str(from_n), from_slot]
        else:
            if widget_idx < len(widgets):
                prompt_node['inputs'][iname] = widgets[widget_idx]
                widget_idx += 1
    
    PROMPT[nid] = prompt_node

# 保存
with open(r"d:\AIUEBridge_Build\空位完整工作流_prompt_v2.json", 'w', encoding='utf-8') as f:
    json.dump({"prompt": PROMPT}, f, indent=2, ensure_ascii=False)

# 验证几个关键节点
print("=== 修正后关键节点 ===")
for nid in ["2", "3", "4", "7", "9", "1012", "1013", "1015", "1016", "1019", "1020", "1021"]:
    if nid in PROMPT:
        node = PROMPT[nid]
        print(f"\n[{nid}] {node['class_type']}")
        for k, v in node['inputs'].items():
            vs = str(v)[:60]
            print(f"  {k}: {vs}")

# 提交完整工作流
print("\n\n=== 提交完整五段式工作流 ===")
try:
    payload = {"prompt": PROMPT, "client_id": "wedding_drama_full"}
    resp = requests.post(f"{COMFY}/prompt", json=payload, timeout=120)
    print(f"Status: {resp.status_code}")
    result = resp.json()
    if resp.status_code == 200:
        print(f"✅ 完整工作流提交成功! prompt_id: {result.get('prompt_id', 'N/A')}")
        print(f"   队列位置: #{result.get('number', 'N/A')}")
    else:
        print(f"❌ 提交失败")
        errors = result.get('node_errors', {})
        print(f"   出错节点数: {len(errors)}")
        for nid, err in list(errors.items())[:5]:
            msgs = [e['message'] for e in err.get('errors', [])]
            print(f"   [{nid}] {PROMPT[nid]['class_type']}: {msgs[0][:80]}")
except Exception as e:
    print(f"Error: {e}")
