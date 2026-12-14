import json
import requests

COMFY = "http://127.0.0.1:8188"
WF_PATH = r"D:\软件\AIUEBridge_SingleWorkstation\AIUEBridge\ComfyUI-master\user\default\workflows\空位_四十秒_五段式H3_16x9.json"

with open(WF_PATH, 'r', encoding='utf-8') as f:
    wf = json.load(f)

print("=" * 60)
print("现成工作流分析")
print("=" * 60)

# 1. Show UNETLoader
for node in wf['nodes']:
    if node['type'] == 'UNETLoader':
        print(f"\n[{node['id']}] UNETLoader")
        print(f"  Title: {node.get('title', '')}")
        print(f"  Model: {node['widgets_values'][0]}")
        # Show links
        for link_id in node.get('outputs', [{}])[0].get('links', []) or []:
            for link in wf['links']:
                if link[0] == link_id:
                    print(f"  Link -> node {link[3]} input slot {link[4]}")

# 2. Show MiniMaxH3ReferenceToVideo config
for node in wf['nodes']:
    if node['type'] == 'MiniMaxH3ReferenceToVideo':
        print(f"\n[{node['id']}] MiniMaxH3ReferenceToVideo")
        print(f"  Title: {node.get('title', '')}")
        print(f"  Widgets (prompt preview):")
        w = node['widgets_values']
        print(f"    Prompt: {str(w[0])[:100]}...")
        print(f"    width: {w[1]}, height: {w[2]}, length: {w[3]}, match: {w[4]}")
        
        # Show links (inputs)
        for inp in node.get('inputs', []):
            if inp.get('link'):
                # Find the link
                for link in wf['links']:
                    if link[0] == inp['link']:
                        from_node = None
                        for n in wf['nodes']:
                            if n['id'] == link[1]:
                                from_node = n
                        from_type = from_node['type'] if from_node else '?'
                        from_title = from_node.get('title', '')[:30] if from_node else '?'
                        print(f"    {inp['name']} <- [{link[1]}] {from_type} ({from_title})")
        break  # Just show first one

# 3. Check API for MiniMaxH3ReferenceToVideo
print("\n" + "=" * 60)
print("ComfyUI API: MiniMaxH3ReferenceToVideo")
print("=" * 60)
try:
    resp = requests.get(f"{COMFY}/object_info/MiniMaxH3ReferenceToVideo", timeout=5)
    info = resp.json()
    node_info = info['MiniMaxH3ReferenceToVideo']
    
    print("\nRequired inputs:")
    for name, itype in node_info.get('input', {}).get('required', {}).items():
        print(f"  {name}: {itype}")
    
    print("\nOptional inputs:")
    for name, itype in node_info.get('input', {}).get('optional', {}).items():
        print(f"  {name}: {itype}")
    
except Exception as e:
    print(f"Error: {e}")

# 4. Check if fl2va model is registered (should be fine as UNET loader)
print("\n" + "=" * 60)
print("可用 MiniMax H3 模型检查")
print("=" * 60)
try:
    resp = requests.get(f"{COMFY}/object_info/UNETLoader", timeout=5)
    info = resp.json()
    models = info['UNETLoader']['input']['required']['unet_name'][0]
    for m in models:
        if 'minimax' in m.lower() or 'h3' in m.lower():
            print(f"  ✅ {m}")
except Exception as e:
    print(f"Error: {e}")

print("\n💡 现成工作流应该可以在 Web UI 直接打开运行")
