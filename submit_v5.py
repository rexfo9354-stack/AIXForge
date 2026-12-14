"""更可靠的方式：直接从原始前端工作流提取完整 prompt."""
import json
import requests

COMFY = "http://127.0.0.1:8188"
WF_PATH = r"D:\软件\AIUEBridge_SingleWorkstation\AIUEBridge\ComfyUI-master\user\default\workflows\空位_四十秒_五段式H3_16x9.json"

with open(WF_PATH, 'r', encoding='utf-8') as f:
    wf = json.load(f)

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
    
    # Skip Note
    if ct == 'Note':
        continue
    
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
    
    # Special handling for special node types
    if ct == "LoadImage":
        # widget_values[0] = filename
        prompt_node["inputs"] = {"image": widgets[0] if widgets else ""}
    
    elif ct == "ComfyMathExpression":
        # widget_values: [expression_string]
        # inputs: values.a link to PrimitiveFloat
        prompt_node["inputs"] = {}
        for inp in node_inputs_frontend:
            if inp.get('link') and inp['link'] in link_map:
                from_n, from_slot, _, _ = link_map[inp['link']]
                prompt_node["inputs"][inp['name']] = [str(from_n), from_slot]
        # expression widget
        widget_idx = 0
        for iname in input_order:
            if iname == 'expression' or iname not in [k.split('.')[0] for k in prompt_node["inputs"].keys()]:
                if widget_idx < len(widgets):
                    prompt_node["inputs"][iname] = widgets[widget_idx]
                    widget_idx += 1
    
    elif ct == "CreateVideo":
        # inputs: images, fps, audio(optional)
        prompt_node["inputs"] = {}
        for inp in node_inputs_frontend:
            if inp.get('link') and inp['link'] in link_map:
                from_n, from_slot, _, _ = link_map[inp['link']]
                prompt_node["inputs"][inp['name']] = [str(from_n), from_slot]
        # fps is widget
        for i, iname in enumerate(['fps', 'bit_depth', 'color_space', 'codec']):
            if i < len(widgets):
                prompt_node["inputs"][iname] = widgets[i]
            elif iname not in prompt_node["inputs"]:
                prompt_node["inputs"][iname] = 24 if iname == 'fps' else 8 if iname == 'bit_depth' else 'auto'
    
    elif ct == "SaveVideo":
        prompt_node["inputs"] = {}
        for inp in node_inputs_frontend:
            if inp.get('link') and inp['link'] in link_map:
                from_n, from_slot, _, _ = link_map[inp['link']]
                prompt_node["inputs"][inp['name']] = [str(from_n), from_slot]
        # filename_prefix, format, codec
        prompt_node["inputs"]["filename_prefix"] = widgets[0] if len(widgets) > 0 else "空位40s/段X"
        prompt_node["inputs"]["format"] = {"key": "mp4", "inputs": {}}
        prompt_node["inputs"]["codec"] = {"key": "h264", "inputs": {"preset": "medium"}}
    
    elif ct == "BasicScheduler":
        prompt_node["inputs"] = {}
        for inp in node_inputs_frontend:
            if inp.get('link') and inp['link'] in link_map:
                from_n, from_slot, _, _ = link_map[inp['link']]
                prompt_node["inputs"][inp['name']] = [str(from_n), from_slot]
        # scheduler, steps, denoise
        for i, val in enumerate(widgets):
            widget_inputs = [k for k in input_order if k not in prompt_node["inputs"]]
            if i < len(widget_inputs):
                prompt_node["inputs"][widget_inputs[i]] = val
    
    elif ct == "SamplerCustomAdvanced":
        prompt_node["inputs"] = {}
        for inp in node_inputs_frontend:
            if inp.get('link') and inp['link'] in link_map:
                from_n, from_slot, _, _ = link_map[inp['link']]
                prompt_node["inputs"][inp['name']] = [str(from_n), from_slot]
    
    elif ct == "MiniMaxH3ReferenceToVideo":
        prompt_node["inputs"] = {}
        for inp in node_inputs_frontend:
            if inp.get('link') and inp['link'] in link_map:
                from_n, from_slot, _, _ = link_map[inp['link']]
                prompt_node["inputs"][inp['name']] = [str(from_n), from_slot]
        # prompt, width, height, length, ref_image_size are widgets
        widget_idx = 0
        for iname in input_order:
            if iname not in prompt_node["inputs"]:
                if widget_idx < len(widgets):
                    prompt_node["inputs"][iname] = widgets[widget_idx]
                    widget_idx += 1
    
    else:
        # Generic handling
        prompt_node["inputs"] = {}
        linked_inputs = set()
        for inp in node_inputs_frontend:
            if inp.get('link') and inp['link'] in link_map:
                from_n, from_slot, _, _ = link_map[inp['link']]
                prompt_node["inputs"][inp['name']] = [str(from_n), from_slot]
                linked_inputs.add(inp['name'])
        
        widget_idx = 0
        for iname in input_order:
            if iname not in linked_inputs and iname != 'values':  # skip special COMFY_AUTOGROW for now
                if widget_idx < len(widgets):
                    prompt_node["inputs"][iname] = widgets[widget_idx]
                    widget_idx += 1
    
    PROMPT[nid] = prompt_node

# Save
with open(r"d:\AIUEBridge_Build\空位完整工作流_prompt_v5.json", 'w', encoding='utf-8') as f:
    json.dump({"prompt": PROMPT}, f, indent=2, ensure_ascii=False)

print(f"节点数: {len(PROMPT)}")
print("\n关键节点验证:")
for nid in ["2", "3", "4", "7", "9", "1010", "1011", "1012", "1020", "1021"]:
    if nid in PROMPT:
        print(f"  [{nid}] {PROMPT[nid]['class_type']}: {list(PROMPT[nid]['inputs'].keys())}")

# Submit
try:
    payload = {"prompt": PROMPT, "client_id": "wedding_drama_final"}
    resp = requests.post(f"{COMFY}/prompt", json=payload, timeout=120)
    print(f"\nStatus: {resp.status_code}")
    result = resp.json()
    if resp.status_code == 200:
        print(f"🎉 提交成功! prompt_id: {result.get('prompt_id')}, 队列#{result.get('number')}")
    else:
        errors = result.get('node_errors', {})
        print(f"❌ {len(errors)} 个节点错误:")
        for nid, err in list(errors.items())[:10]:
            msgs = [e['message'][:80] for e in err.get('errors', [])]
            print(f"  [{nid}] {PROMPT.get(nid, {}).get('class_type', '?')}: {msgs}")
        if not errors:
            print(f"  原始错误: {result.get('error', {}).get('message', '')}")
except Exception as e:
    print(f"Error: {e}")
