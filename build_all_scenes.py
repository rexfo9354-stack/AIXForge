"""Complete workflow generator - SIMPLIFIED single-image references."""
import json
import urllib.request
import urllib.error
import time

COMFY_URL = "http://127.0.0.1:8188"

# Each scene uses ONE primary reference image for consistency
SCENES = [
    {
        "id": 1,
        "name": "Scene1_EmptySeat",
        "primary_ref": "wedding_scene.png",
        "all_refs": ["bride.png", "groom.png", "wedding_scene.png"],
        "duration": 10,
        "prompt": (
            "A cinematic luxury wedding banquet scene. Chinese groom in dark navy blue suit with wine "
            "red tie and red rose boutonniere sits at main table. Beautiful Chinese bride in elaborate "
            "red Chinese wedding dress with golden floral crown stands slightly behind him. Next to them "
            "is an empty golden Chiavari banquet chair with white rose bouquet draped over backrest and "
            "phone stand in front. Red tablecloth on main table. Warm chandelier lighting hanging above. "
            "Blurred guests in formal attire at background tables. Medium shot, camera slowly pushes in "
            "toward the empty chair, ending focused on white roses. Shallow depth of field. Elegant "
            "emotional atmosphere. No text, no phone screen content, no watermarks."
        ),
    },
    {
        "id": 2,
        "name": "Scene2_Dial",
        "primary_ref": "bride.png",
        "all_refs": ["bride.png", "groom.png"],
        "duration": 10,
        "prompt": (
            "Extreme close-up side profile of beautiful Chinese bride in red wedding dress with golden "
            "floral crown. Eyes slightly reddened, on verge of tears. Background completely blurred in "
            "bokeh. She picks up smartphone with trembling fingers. Phone screen lights up casting soft "
            "blue glow on her cheek. From edge of frame, groom's gentle hand reaches in and covers hers. "
            "He nods softly behind her. Her thumb hovers then presses dial button. Warm soft side "
            "lighting. Cinematic shallow depth of field, intimate emotional tension. No text on phone "
            "screen, no contact names."
        ),
    },
    {
        "id": 3,
        "name": "Scene3_Waiting",
        "primary_ref": "wedding_scene.png",
        "all_refs": ["wedding_scene.png", "bride.png"],
        "duration": 10,
        "prompt": (
            "Low angle close-up of elegant golden Chiavari banquet chair with large bouquet of white "
            "roses tied with sheer cream ribbon draped over backrest. A simple phone stand in front with "
            "smartphone resting - phone vibrates slightly causing rose petals to tremble. At bottom "
            "edge of frame, a small glimpse of red wedding dress hem catches warm light. Camera slightly "
            "shifts then settles on white roses and vibrating phone. Warm soft golden lighting. Quiet, "
            "suspenseful, anticipatory atmosphere. No faces visible except dress edge. No text on phone. "
            "No supernatural elements. Cinematic composition."
        ),
    },
    {
        "id": 4,
        "name": "Scene4_Message",
        "primary_ref": "bride.png",
        "all_refs": ["bride.png", "groom.png", "wedding_scene.png"],
        "duration": 10,
        "prompt": (
            "Close-up side profile of Chinese bride in red wedding dress with golden floral crown. "
            "She presses smartphone firmly to her ear. Phone screen light illuminates half her face. "
            "Eyes first calm then suddenly widen with shock. Lips part slightly. Tears silently slide "
            "down her cheek. She presses her other hand to her mouth to suppress sobs. From right edge, "
            "groom in dark navy suit gently leans in, gripping the back of empty golden chair. Warm "
            "soft glowing cinematic lighting. Camera slowly pushes in. Emotional breakdown, restrained "
            "grief. No grandmother figure. No text on phone screen."
        ),
    },
    {
        "id": 5,
        "name": "Scene5_Toast",
        "primary_ref": "wedding_scene.png",
        "all_refs": ["bride.png", "groom.png", "wedding_scene.png"],
        "duration": 10,
        "prompt": (
            "Bride in red wedding dress with golden crown gently places smartphone down on white rose "
            "bouquet on empty golden chair. She and groom in dark navy suit with red boutonniere both "
            "raise crystal champagne glasses. They bow heads slightly toward empty chair - respectful "
            "gesture. Warm spotlight on empty chair and bouquet. Blurred guests rise to feet in "
            "background, raising glasses. Camera slowly pulls back from medium close-up to wider shot. "
            "Entire image gradually fades to pure white at end. Reverent, gentle, hopeful. No "
            "grandmother figure. No text anywhere."
        ),
    },
]


def build_workflow(scene):
    """Build workflow - LoadImage -> Kling -> SaveVideo"""
    return {
        "1": {
            "class_type": "LoadImage",
            "inputs": {"image": scene["primary_ref"]}
        },
        "2": {
            "class_type": "KlingOmniProImageToVideoNode",
            "inputs": {
                "model_name": "kling-v3-omni",
                "prompt": scene["prompt"],
                "aspect_ratio": "16:9",
                "duration": scene["duration"],
                "reference_images": ["1", 0],
                "resolution": "1080p",
                "storyboards": {"key": "disabled", "inputs": {}},
                "generate_audio": False,
                "seed": 12345
            }
        },
        "3": {
            "class_type": "SaveVideo",
            "inputs": {
                "video": ["2", 0],
                "filename_prefix": scene["name"],
                "format": {"key": "mp4", "inputs": {}},
                "codec": {"key": "h264", "inputs": {"preset": "medium"}}
            }
        }
    }


def submit_workflow(workflow_dict):
    payload = {"prompt": workflow_dict, "client_id": "wedding_drama"}
    data = json.dumps(payload).encode('utf-8')
    req = urllib.request.Request(
        f"{COMFY_URL}/prompt",
        data=data,
        headers={'Content-Type': 'application/json'}
    )
    with urllib.request.urlopen(req, timeout=60) as resp:
        return json.loads(resp.read())


def main():
    print("=" * 70)
    print("婚礼短剧《空位的思念》- 5 片段 × 10 秒")
    print("=" * 70)
    
    results = []
    
    for scene in SCENES:
        print(f"\n▶ 片段 {scene['id']}: {scene['name']}")
        print(f"  主参考图: {scene['primary_ref']}")
        print(f"  全部参考图: {scene['all_refs']}")
        
        workflow = build_workflow(scene)
        
        # Save JSON
        fname = f"scene{scene['id']}_{scene['name']}.json"
        with open(fname, 'w', encoding='utf-8') as f:
            json.dump(workflow, f, indent=2, ensure_ascii=False)
        print(f"  ✓ 已保存: {fname}")
        
        # Submit
        try:
            result = submit_workflow(workflow)
            pid = result.get('prompt_id', 'N/A')
            queue_num = result.get('number', 'N/A')
            print(f"  ✓ 已提交! prompt_id={pid[:16]}... 队列#{queue_num}")
            results.append({"id": scene["id"], "name": scene["name"], "pid": pid, "queue": queue_num})
        except urllib.error.HTTPError as e:
            body = ''
            try: body = e.read().decode('utf-8')[:200]
            except: pass
            print(f"  ✗ 提交失败 HTTP{e.code}: {body}")
            results.append({"id": scene["id"], "name": scene["name"], "error": f"HTTP{e.code}"})
        except Exception as e:
            print(f"  ✗ 提交失败: {e}")
            results.append({"id": scene["id"], "name": scene["name"], "error": str(e)[:50]})
        
        time.sleep(0.5)
    
    print("\n" + "=" * 70)
    print("提交状态汇总")
    print("=" * 70)
    success = [r for r in results if "pid" in r]
    failed = [r for r in results if "error" in r]
    
    print(f"\n✅ 成功: {len(success)}/5")
    for r in success:
        print(f"   片段{r['id']} {r['name']}: prompt {r['pid'][:12]}... Q#{r['queue']}")
    
    if failed:
        print(f"\n❌ 失败: {len(failed)}/5")
        for r in failed:
            print(f"   片段{r['id']} {r['name']}: {r['error']}")
    
    print(f"\n💡 打开 http://127.0.0.1:8188/ 查看进度")
    print(f"💡 视频输出: ComfyUI/output/{SCENES[0]['name']}*/")
    
    return success, failed


if __name__ == "__main__":
    main()
