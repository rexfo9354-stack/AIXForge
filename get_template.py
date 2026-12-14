import json
import requests

COMFY = "http://127.0.0.1:8188"

# Get history
resp = requests.get(f"{COMFY}/history", timeout=10)
data = resp.json()

# Find a successful task
for key, entry in data.items():
    if entry['status']['status_str'] == 'success' and 'prompt' in entry:
        prompt = entry['prompt'][2]  # prompt dict at index 2
        print(f"=== 成功任务模板 ===")
        print(f"prompt_id: {key}")
        print(f"节点数: {len(prompt)}")
        print()
        
        # Show each node's inputs
        for nid, node in prompt.items():
            ct = node['class_type']
            print(f"[{nid}] {ct}")
            for iname, ival in node['inputs'].items():
                ival_str = str(ival)[:80]
                print(f"  {iname}: {ival_str}")
            print()
        
        # Save as template
        with open(r"d:\AIUEBridge_Build\template_prompt.json", 'w', encoding='utf-8') as f:
            json.dump({"prompt": prompt}, f, indent=2, ensure_ascii=False)
        print(f"✅ 已保存到 template_prompt.json")
        break
