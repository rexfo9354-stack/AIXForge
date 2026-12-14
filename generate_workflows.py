"""
婚礼短剧《空位的思念》- ComfyUI 工作流生成器
5个片段 x 10秒视频 (可用 KlingOmniProImageToVideoNode)
"""
import json
import urllib.request
import urllib.parse
import time
import random

COMFY_URL = "http://127.0.0.1:8188"

# ============================================================
# 5个片段的详细 Prompt
# ============================================================

SCENES = [
    {
        "id": 1,
        "name": "Scene1_EmptySeat",
        "description": "空位 | 0-8秒",
        "duration": 10,  # Kling 支持 3-15 秒
        "audio": False,  # 后期配音
        "reference_images": ["bride.png", "groom.png", "wedding_scene.png"],
        "prompt": (
            "A cinematic wedding banquet scene. The groom in a dark navy blue suit with wine red tie "
            "and red rose boutonniere sits at the main table. The bride in a red Chinese wedding dress "
            "with golden floral crown stands slightly behind him. Next to them is an empty golden banquet "
            "chair with a white rose bouquet draped over the backrest and a phone stand in front. "
            "The main table has a red tablecloth. Warm chandelier lighting hangs from above. Blurred "
            "guests in the background. The camera starts at medium shot showing both bride and groom, "
            "then slowly pushes in toward the empty chair, ending focused on the white roses. "
            "Bride has eyes slightly downcast. Groom's smile is subtle, lips closed. "
            "Elegant, emotional, respectful atmosphere. Cinematic lighting, shallow depth of field. "
            "No text or letters on any surface."
        ),
        "negative_prompt": "text, writing, watermark, distorted face, cartoon, anime, multiple faces, close-up phone screen text",
    },
    {
        "id": 2,
        "name": "Scene2_Dial",
        "description": "拨号 | 8-16秒",
        "duration": 10,
        "audio": False,
        "reference_images": ["bride.png", "groom.png"],
        "prompt": (
            "A close-up side profile shot of a beautiful Chinese bride in red wedding dress with "
            "golden floral crown. Her eyes are slightly reddened, on the verge of tears. The scene is "
            "extreme shallow depth of field with everything blurred behind her. She picks up a smartphone "
            "with both hands. The screen lights up casting a soft glow on her face. Behind her, the "
            "groom's hand gently covers hers from the side, nodding softly. Her thumb moves to press the "
            "dial button. Warm side lighting. Her lips barely move once, keeping expression controlled. "
            "Emotional but restrained. Cinematic close-up, intimate atmosphere. No text on phone screen."
        ),
        "negative_prompt": "text on phone, contact names, avatar faces, distorted face, cartoon, wide angle, full body shot",
    },
    {
        "id": 3,
        "name": "Scene3_Waiting",
        "description": "等待 | 16-24秒",
        "duration": 10,
        "audio": False,
        "reference_images": ["wedding_scene.png", "bride.png"],
        "prompt": (
            "Low angle close-up shot of an empty golden banquet chair with a white rose bouquet draped "
            "over the backrest. A smartphone sits in a simple phone stand in front of the chair. The phone "
            "vibrates slightly. White rose petals tremble gently from the vibration. At the very edge of "
            "the frame, a small portion of the bride's red wedding dress hem is visible. The camera "
            "slightly shifts, then settles on the white roses and vibrating phone. Warm soft lighting. "
            "Quiet, suspenseful, anticipatory atmosphere. No face visible except edge of red dress. "
            "No text on phone screen. Cinematic composition."
        ),
        "negative_prompt": "text, phone screen content, face in frame except dress edge, ghostly figure, cartoon, supernatural glow",
    },
    {
        "id": 4,
        "name": "Scene4_Message",
        "description": "留言 | 24-32秒",
        "duration": 10,
        "audio": False,
        "reference_images": ["bride.png", "groom.png", "wedding_scene.png"],
        "prompt": (
            "Close-up side profile of the Chinese bride in red wedding dress with golden floral crown. "
            "She holds a smartphone pressed to her ear. The screen's soft light illuminates half her face. "
            "Her eyes widen slightly with shock, then tears begin to silently slide down her cheek. She "
            "presses her hand to her mouth to suppress sobs. From the right side of frame, the groom in "
            "dark navy suit leans in slightly, reaching to gently grip the empty golden chair backrest. "
            "Warm soft glowing lighting. The camera slowly pushes in. Emotional breakdown, restrained "
            "crying, no wailing. No grandmother figure appears. No text on phone screen. Cinematic."
        ),
        "negative_prompt": "grandma face, old woman, text on phone, watermark, distorted face, cartoon, loud expression",
    },
    {
        "id": 5,
        "name": "Scene5_Toast",
        "description": "敬酒 | 32-40秒",
        "duration": 10,
        "audio": False,
        "reference_images": ["bride.png", "groom.png", "wedding_scene.png"],
        "prompt": (
            "The bride gently places her smartphone next to the white roses on the empty golden chair. "
            "She and the groom raise champagne glasses together. They bow slightly toward the empty chair "
            "and the white roses. A warm spotlight falls on the empty chair and bouquet. In the background, "
            "blurred guests rise to their feet, glasses raised. The camera slowly pulls back from medium "
            "close-up to wider shot. The image gradually fades to pure white at the end. Reverent, gentle, "
            "emotional conclusion. No grandmother figure. No text on phone screen. Cinematic wedding "
            "banquet atmosphere. Soft warm lighting throughout."
        ),
        "negative_prompt": "grandma figure, old woman, text, watermark, supernatural glow, ghost, cartoon, bright flash",
    },
]


def submit_workflow(prompt_workflow):
    """Submit workflow to ComfyUI and return prompt_id"""
    data = json.dumps(prompt_workflow).encode('utf-8')
    req = urllib.request.Request(
        f"{COMFY_URL}/prompt",
        data=data,
        headers={'Content-Type': 'application/json'}
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        result = json.loads(resp.read())
    return result


def build_workflow(scene):
    """Build ComfyUI workflow dict for one scene"""
    nodes = []
    node_id = 1
    
    # --- LoadImage nodes for references ---
    load_image_nodes = []
    for i, ref_img in enumerate(scene["reference_images"]):
        nid = node_id
        nodes.append({
            "id": nid,
            "type": "LoadImage",
            "pos": [50, 50 + i * 120],
            "size": [315, 314],
            "flags": 0,
            "order": node_id,
            "mode": 0,
            "outputs": [
                {"name": "IMAGE", "type": "IMAGE", "links": [1000 + i * 2], "slot_index": 0},
                {"name": "MASK", "type": "MASK", "links": [1000 + i * 2 + 1], "slot_index": 1}
            ],
            "properties": {},
            "widgets_values": [ref_img]
        })
        load_image_nodes.append((nid, ref_img))
        node_id += 1

    # --- KlingOmniProImageToVideoNode ---
    video_node_id = node_id
    # Build reference images list widget value format
    # The widget takes a list of filenames or image refs
    ref_filenames = scene["reference_images"]
    
    nodes.append({
        "id": video_node_id,
        "type": "KlingOmniProImageToVideoNode",
        "pos": [450, 50],
        "size": [400, 300],
        "flags": 0,
        "order": node_id,
        "mode": 0,
        "outputs": [
            {"name": "VIDEO", "type": "VIDEO", "links": [2000], "slot_index": 0},
            {"name": "video_id", "type": "STRING", "links": None, "slot_index": 1},
            {"name": "duration", "type": "STRING", "links": None, "slot_index": 2}
        ],
        "properties": {},
        "widgets_values": [
            "kling-v3-omni",           # model_name
            scene["prompt"],           # prompt
            "16:9",                    # aspect_ratio
            scene["duration"],         # duration (3-15s)
            ref_filenames,             # reference_images
            "1080p",                   # resolution
            "disabled",                # storyboards
            scene["audio"],            # generate_audio
            random.randint(1, 999999)  # seed
        ]
    })
    node_id += 1

    # --- SaveVideo ---
    save_node_id = node_id
    nodes.append({
        "id": save_node_id,
        "type": "SaveVideo",
        "pos": [900, 50],
        "size": [315, 270],
        "flags": 0,
        "order": node_id,
        "mode": 0,
        "outputs": [
            {"name": "FILENAME", "type": "STRING", "links": None, "slot_index": 0}
        ],
        "properties": {},
        "widgets_values": [
            scene["name"],             # filename_prefix
            "video/h264-mp4",          # format
            "none",                    # pix_fmt/bits
            1,                         # crf/quality
            False                      # save_metadata
        ]
    })
    node_id += 1
    
    # --- PreviewAny ---
    preview_node_id = node_id
    nodes.append({
        "id": preview_node_id,
        "type": "PreviewAny",
        "pos": [1250, 50],
        "size": [315, 314],
        "flags": 0,
        "order": node_id,
        "mode": 0,
        "outputs": [],
        "properties": {},
        "widgets_values": []
    })

    # --- Links ---
    links = []
    # LoadImage -> KlingOmniProImageToVideoNode reference_images input
    # For reference_images, we don't link via wires - the widget stores filenames directly
    
    # KlingOmniProImageToVideoNode VIDEO output -> SaveVideo input
    links.append([2000, video_node_id, 0, save_node_id, 0, "VIDEO"])
    
    # KlingOmniProImageToVideoNode VIDEO output -> PreviewAny
    links.append([2001, video_node_id, 0, preview_node_id, 0, "VIDEO"])

    workflow = {
        "nodes": nodes,
        "links": links,
        "groups": [],
        "config": {},
        "extra": {},
        "version": 0.4
    }
    return workflow


def build_prompt_workflow(scene):
    """Build /prompt API format workflow"""
    # For /prompt API, we need prompt dict format
    # Let's create a simpler version
    
    prompt = {
        "1": {
            "class_type": "KlingOmniProImageToVideoNode",
            "inputs": {
                "model_name": "kling-v3-omni",
                "prompt": scene["prompt"],
                "aspect_ratio": "16:9",
                "duration": scene["duration"],
                "reference_images": scene["reference_images"],
                "resolution": "1080p",
                "storyboards": "disabled",
                "generate_audio": scene["audio"],
                "seed": random.randint(1, 999999)
            }
        },
        "2": {
            "class_type": "SaveVideo",
            "inputs": {
                "filename_prefix": scene["name"],
                "format": "video/h264-mp4",
                "pix_fmt": "none",
                "crf": 1,
                "save_metadata": False,
                "video": ["1", 0]
            }
        }
    }
    return prompt


def main():
    print("=" * 60)
    print("婚礼短剧《空位的思念》- ComfyUI 工作流生成器")
    print("=" * 60)
    
    all_workflows = {}
    
    for scene in SCENES:
        print(f"\n--- 片段 {scene['id']}: {scene['name']} ({scene['description']}) ---")
        
        # Build frontend workflow for saving
        frontend_wf = build_workflow(scene)
        all_workflows[scene["name"]] = {
            "frontend": frontend_wf,
            "prompt": build_prompt_workflow(scene),
            "scene": scene
        }
        
        # Save frontend workflow as JSON (can be imported via ComfyUI Web UI)
        wf_path = f"scene{scene['id']}_workflow.json"
        with open(wf_path, 'w', encoding='utf-8') as f:
            json.dump(frontend_wf, f, indent=2, ensure_ascii=False)
        print(f"  ✓ Frontend workflow saved: {wf_path}")
        
        # Save prompt API format
        prompt_path = f"scene{scene['id']}_prompt.json"
        with open(prompt_path, 'w', encoding='utf-8') as f:
            json.dump(build_prompt_workflow(scene), f, indent=2, ensure_ascii=False)
        print(f"  ✓ Prompt API workflow saved: {prompt_path}")
    
    # Also save all-in-one summary
    summary = {
        "project": "婚礼短剧《空位的思念》",
        "total_scenes": len(SCENES),
        "scenes": [{
            "id": s["id"],
            "name": s["name"],
            "description": s["description"],
            "duration_sec": s["duration"],
            "reference_images": s["reference_images"],
            "prompt": s["prompt"],
            "negative_prompt": s["negative_prompt"]
        } for s in SCENES]
    }
    with open("all_scenes_summary.json", 'w', encoding='utf-8') as f:
        json.dump(summary, f, indent=2, ensure_ascii=False)
    print(f"\n✓ All scenes summary saved: all_scenes_summary.json")
    
    # Try submitting first scene to test
    print("\n" + "=" * 60)
    print("测试提交第一个片段...")
    print("=" * 60)
    
    test_prompt = build_prompt_workflow(SCENES[0])
    print(json.dumps(test_prompt, indent=2, ensure_ascii=False))
    
    try:
        result = submit_workflow(test_prompt)
        print(f"\n✓ 提交成功! prompt_id: {result.get('prompt_id', 'N/A')}")
        print(f"  Queue position: {result.get('number', 'N/A')}")
    except Exception as e:
        print(f"\n✗ 提交失败: {e}")
        print("  这是正常的 - Kling API 需要 API Key 才能运行")
        print("  请在 ComfyUI Web UI 中打开工作流手动运行")


if __name__ == "__main__":
    main()
