"""从现成前端工作流提取正确的 prompt API 格式."""
import json
import requests
import re

COMFY = "http://127.0.0.1:8188"
WF_PATH = r"D:\软件\AIUEBridge_SingleWorkstation\AIUEBridge\ComfyUI-master\user\default\workflows\空位_四十秒_五段式H3_16x9.json"

# 读取前端工作流
with open(WF_PATH, 'r', encoding='utf-8') as f:
    wf = json.load(f)

print(f"前端工作流: {len(wf['nodes'])} 节点, {len(wf['links'])} 连线")

# 构建 link map: link_id -> (from_node, from_slot, to_node, to_slot)
link_map = {}
for link in wf['links']:
    link_id, from_n, from_slot, to_n, to_slot, _ = link
    link_map[link_id] = (from_n, from_slot, to_n, to_slot)

# 构建 node output map: node_id -> list of output link_ids
node_output_links = {}
for node in wf['nodes']:
    nid = node['id']
    node_output_links[nid] = []
    for out in node.get('outputs', []):
        for link_id in (out.get('links') or []):
            node_output_links[nid].append((out.get('name', ''), out.get('slot_index', 0), link_id))

print(f"\nLink map: {len(link_map)} entries")

# 获取每个节点的输入定义
def get_node_info(class_type):
    try:
        resp = requests.get(f"{COMFY}/object_info/{class_type}", timeout=5)
        return resp.json().get(class_type, {})
    except:
        return {}

# 建立节点的输入 slot 索引到 input_name 的映射
node_input_names = {}  # class_type -> [(slot_index, input_name), ...]
node_output_names = {}  # class_type -> [(slot_index, output_name), ...]

for node in wf['nodes']:
    ct = node['type']
    if ct in node_input_names:
        continue
    info = get_node_info(ct)
    
    inputs_info = info.get('input', {})
    required = inputs_info.get('required', {}) or {}
    optional = inputs_info.get('optional', {}) or {}
    all_inputs = {**required, **optional}
    
    # 获取 input_order
    input_order = inputs_info.get('input_order', {}).get('required', []) or []
    opt_order = inputs_info.get('input_order', {}).get('optional', []) or []
    input_order = input_order + opt_order
    
    node_input_names[ct] = input_order
    
    # outputs
    outputs_info = info.get('output_name', []) or []
    node_output_names[ct] = outputs_info

print(f"节点类型数: {len(node_input_names)}")

# 现在构建 prompt 格式
PROMPT = {}

for node in wf['nodes']:
    nid = str(node['id'])
    ct = node['type']
    prompt_node = {"class_type": ct, "inputs": {}}
    
    # 处理 widget_values (纯文本/数值输入)
    widgets = node.get('widgets_values', [])
    
    # 获取这个节点的 inputs
    input_names = node_input_names.get(ct, [])
    node_inputs_def = node.get('inputs', []) or []
    
    # 先处理连线（有 link 的输入）
    for inp in node_inputs_def:
        if inp.get('link'):
            link_id = inp['link']
            if link_id in link_map:
                from_node, from_slot, to_node, to_slot = link_map[link_id]
                # 找到 input name
                iname = inp['name']
                prompt_node['inputs'][iname] = [str(from_node), from_slot]
    
    # 再处理 widgets
    # 需要知道 widgets 和 inputs 的对应关系
    # 一般来说，widgets 从 widget_values 开始，inputs 从 input_order 开始
    # 但连线占用了 inputs 的位置
    
    # 找到哪些 input 没有 link（即 widget 输入）
    linked_inputs = set(inp['name'] for inp in node_inputs_def if inp.get('link'))
    
    # Widget-only inputs: 在 input_order 里但不在 linked_inputs 里
    widget_inputs = [n for n in input_names if n not in linked_inputs]
    
    for i, iname in enumerate(widget_inputs):
        if i < len(widgets):
            prompt_node['inputs'][iname] = widgets[i]
    
    PROMPT[nid] = prompt_node

# 现在保存完整 prompt
out_path = r"d:\AIUEBridge_Build\空位完整工作流_prompt.json"
with open(out_path, 'w', encoding='utf-8') as f:
    json.dump({"prompt": PROMPT}, f, indent=2, ensure_ascii=False)
print(f"\n✅ 完整 prompt 工作流已保存: {out_path}")

# 验证关键节点
print("\n=== 验证关键节点 ===")
for nid in ["2", "4", "5", "6", "1012", "1017", "1018", "1019", "1020", "1021"]:
    if nid in PROMPT:
        node = PROMPT[nid]
        print(f"\n[{nid}] {node['class_type']}")
        for iname, ival in node['inputs'].items():
            ival_str = str(ival)[:80]
            print(f"  {iname}: {ival_str}")

# 先只提交第 1 段测试
print("\n\n=== 提交第 1 段测试 ===")
scene1_nodes = ["2", "3", "4", "5", "6", 
                "1010", "1011", "1012", "1013", "1014", "1015", "1016", "1017", "1018", "1019", "1020", "1021"]

SCENE1 = {k: v for k, v in PROMPT.items() if k in scene1_nodes}

# 修正 CreateVideo 和 SaveVideo 的 format/codec
if "1020" in SCENE1:
    # Check CreateVideo inputs
    info = get_node_info("CreateVideo")
    print(f"CreateVideo input_order: {info.get('input_order')}")
    print(f"CreateVideo outputs: {info.get('output_name')}")
    
if "1021" in SCENE1:
    info = get_node_info("SaveVideo")
    print(f"SaveVideo input_order: {info.get('input_order')}")

# 用 requests 提交
try:
    payload = {"prompt": SCENE1, "client_id": "wedding_drama"}
    resp = requests.post(f"{COMFY}/prompt", json=payload, timeout=60)
    print(f"\nStatus: {resp.status_code}")
    result = resp.json()
    if resp.status_code == 200:
        print(f"✅ 第1段提交成功! prompt_id: {result.get('prompt_id', 'N/A')}")
    else:
        print(f"❌ 提交失败")
        errors = result.get('node_errors', {})
        for nid, err in errors.items():
            print(f"  节点 {nid}: {err}")
except Exception as e:
    print(f"Error: {e}")
