"""Upload images to running ComfyUI (E:\comfyUI\ComfyUI) via API."""
import requests
import os
import sys

COMFY = "http://127.0.0.1:8188"
SRC_BASE = r"D:\软件\AIUEBridge_SingleWorkstation\AIUEBridge\ComfyUI-master\input"

def upload_image(filepath, subfolder="", overwrite="true"):
    """Upload image to ComfyUI input directory."""
    if not os.path.exists(filepath):
        print(f"  ❌ File not found: {filepath}")
        return False
    
    filename = os.path.basename(filepath)
    try:
        with open(filepath, 'rb') as f:
            files = {'image': (filename, f, 'image/png')}
            data = {
                'overwrite': overwrite,
                'type': 'input',
                'subfolder': subfolder
            }
            resp = requests.post(f"{COMFY}/upload/image", files=files, data=data, timeout=30)
            if resp.status_code == 200:
                result = resp.json()
                print(f"  ✅ {filename} -> {result.get('subfolder', '')}/{result.get('name', '')}")
                return True
            else:
                print(f"  ❌ HTTP {resp.status_code}: {resp.text[:200]}")
                return False
    except Exception as e:
        print(f"  ❌ {filename}: {e}")
        return False

def check_available():
    """Check what images ComfyUI currently sees."""
    try:
        resp = requests.get(f"{COMFY}/object_info/LoadImage", timeout=10)
        data = resp.json()
        all_imgs = data["LoadImage"]["input"]["required"]["image"][0]
        return all_imgs
    except Exception as e:
        print(f"Error checking: {e}")
        return []

if __name__ == "__main__":
    existing = check_available()
    print(f"当前可用图片: {len(existing)} 张")
    
    # 1. Upload 4 reference images
    print("\n=== 上传 4 张参考图 ===")
    refs = ['bride.png', 'groom.png', 'grandma.png', 'wedding_scene.png']
    for r in refs:
        path = os.path.join(SRC_BASE, r)
        upload_image(path)
    
    # 2. Upload 10 keyframes to kongwei_scenes/
    print("\n=== 上传 10 张关键帧到 kongwei_scenes/ ===")
    for i in range(1, 6):
        for pos in ['start', 'end']:
            fname = f"shot{i}_{pos}.png"
            path = os.path.join(SRC_BASE, 'kongwei_scenes', fname)
            upload_image(path, subfolder='kongwei_scenes')
    
    # 3. Verify
    print("\n=== 验证上传结果 ===")
    new_existing = check_available()
    kw = [x for x in new_existing if 'kongwei' in x]
    print(f"kongwei_scenes 图片: {len(kw)} 张")
    for k in kw:
        print(f"  ✅ {k}")
