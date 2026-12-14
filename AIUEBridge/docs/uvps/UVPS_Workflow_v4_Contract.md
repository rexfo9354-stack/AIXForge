# UVPS Workflow v4 Contract (P0)

> Status: **P0 read-only verification — awaiting human review**. No workflow files were modified.

## 1. Target Workflow

| Field | Value | Evidence |
|---|---|---|
| workflow_id | `minimax_h3_ref2vid` | DB `workflows` row |
| version | `4` | DB row / disk schema |
| checksum | `41591a152f0513961aca5d376e2dd63fd5e708328296ff1052379e2666aa7497` | DB `workflows.checksum` |
| workflow file | `Saved/AIUEBridgeData/workflows/comfyui/minimax_h3_ref2vid/v4/workflow.json` | DB `workflow_file` |
| schema file | `Saved/AIUEBridgeData/workflows/comfyui/minimax_h3_ref2vid/v4/schema.json` | disk |
| outputs node | `92` | schema `x-comfyui.outputs.node` |
| limits | max 2048x2048, formats MP4 | schema `x-comfyui.limits` |

## 2. Registered Parameter Contract (Real)

Source: `Saved/.../minimax_h3_ref2vid/v4/schema.json`

### Required
- `prompt` (string)
- `ref_images` (array, 1-8 items, string filenames)

### Properties
| Param | Type | Default/Constraint | Mapping |
|---|---|---|---|
| `prompt` | string | required | node `133`, input `prompt` |
| `ref_images` | array[string], minItems 1, maxItems 8 | required | `x-comfyui.multi_image` |
| `width` | integer | default 480, min 64, max 2048, step 16 | node `133`, input `width` |
| `height` | integer | default 864, min 64, max 2048, step 16 | node `133`, input `height` |
| `duration` | integer | default 10, enum [6,10] | node `135`, input `value` |
| `ref_image_size` | integer | default 512, enum [384,512,768] | node `133`, input `ref_image_size` |
| `seed` | integer | default 0, 0..18446744073709551615 | node `131`, input `noise_seed` |
| `steps` | integer | default 8, min 1, max 100 | node `126`, input `steps` |
| `lora_strength` | number | default 1, 0..2 | node `142`, input `strength_model` |

### Not Present in v4 Schema
The following UVPS-oriented fields are **not** in the registered v4 schema: `subject_definitions`, `retention_analysis`, `detailed_description`, `overall_soundscape`, `non_diegetic_music`, `integrated_multimodal_description`. The workflow accepts a single `prompt` string.

## 3. x-comfyui.multi_image Contract

```json
{
  "param": "ref_images",
  "batch_node": "133",
  "input_prefix": "ref_images.ref_image_",
  "first_node": "114",
  "load_node": {"class_type": "LoadImage", "input": "image"}
}
```

**Critical observation:** no `"mode"` field is present.

## 4. Registry Behavior Evidence

Source: `mcp_server/adapters/comfyui/registry.py`
- `build_prompt()` dispatches multi-image by `multi_cfg.get("mode")` (`registry.py:463-491`).
- `mode == "named"` -> `_expand_named_images`
- `mode == "batch_chain"` -> `_expand_batch_chain_images`
- else -> `_expand_multi_images`
- `_expand_multi_images()` validates `batch_node`, cleans dynamic `input_prefix*` inputs except index 0, then only iterates `clean[1:]`, creating dynamic LoadImage nodes and wiring `prefix+str(index)` to batch node (`registry.py:217-266`). It **never writes `first_node`**.

## 5. Repro Probe (Read-Only)

Probe: `D:\UE_Temp\opencode\p0_ref2vid_prompt.py` (temp, not in repo). Executed against real v4 workflow/schema with `ref_images=['refA.png','refB.png']`.

Observed output:
```text
applied: {"prompt": {"node": "133", "input": "prompt"}, "ref_images": {"node": "133", "input": "multi_image"}, "width": {"node": "133", "input": "width"}, "height": {"node": "133", "input": "height"}, "duration": {"node": "135", "input": "value"}, "ref_image_size": {"node": "133", "input": "ref_image_size"}, "seed": {"node": "131", "input": "noise_seed"}, "steps": {"node": "126", "input": "steps"}, "lora_strength": {"node": "142", "input": "strength_model"}}
node114 image: {'image': 'example.png'}
node133 ref keys: {'ref_images.ref_image_0': ['114', 0], 'ref_images.ref_image_1': ['900001', 0]}
dyn nodes: ['900001']
```

## 6. Defect Conclusion

**Confirmed defect (G1):** for v4, the first user-supplied reference image is ignored by the compiled prompt because `first_node` (114) retains template placeholder `example.png`. Only `ref_images[1:]` are appended as dynamic inputs. This breaks the intended binding order where user `ref_images[0]` should be Picture 1 / `ref_image_0`.

## 7. UVPS Design Implications

| UVPS expectation | v4 reality | Gap |
|---|---|---|
| 6 structured Ref2VA fields | single `prompt` string | Compiler must serialize 6 fields into `prompt`, or workflow/schema version must evolve. |
| Binding order Picture 1..N = `ref_images[0..N-1]` | `ref_images[0]` not applied to first_node in default mode | Must be fixed before any UVPS runtime submission. |
| Stable workflow contract | schema has required prompt/ref_images only | P4 compiler target is narrow and explicit. |

## 8. Required Decision Before P4

1. **Fix strategy:** either change registry default `_expand_multi_images` to set `first_node` input from `clean[0]`, or add an explicit `mode` to v4 schema and support it. Registry fix has broader impact; schema-mode fix is local but requires workflow metadata/version decision.
2. **Compatibility:** verify no other workflows rely on current default behavior where first node is template-owned.
3. **Prompt serialization:** define canonical serialization from UVPS 6 fields into v4 `prompt`, with escaping/newline rules and tests.
4. **No P4 submission** until G1 is resolved and regression-covered.
