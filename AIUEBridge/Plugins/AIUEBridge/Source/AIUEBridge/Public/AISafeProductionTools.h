#pragma once

#include "CoreMinimal.h"
#include "AIUEBridgeTypes.h"

/**
 * PHASE 04 — UE 安全生产工具。
 *
 * 安全约定：
 *  - 全部在 Game Thread（命令队列）执行；
 *  - 资产写入仅允许 /Game/ 下的长包名路径；
 *  - 默认不覆盖、不删除已有资产；
 *  - 失败返回结构化 error_code。
 */
class FAISafeProductionTools
{
public:
	static FAIToolResponse GetProjectInfo(const TSharedPtr<FJsonObject>& Params);
	static FAIToolResponse ImportTexture(const TSharedPtr<FJsonObject>& Params);
	/** 导入 glb/gltf/fbx/obj 模型，返回 StaticMesh 对象路径。 */
	static FAIToolResponse ImportModel(const TSharedPtr<FJsonObject>& Params);
	static FAIToolResponse CreateMaterialFromTexture(const TSharedPtr<FJsonObject>& Params);
	/** 在已有材质上增加纹理采样，并接到允许的材质引脚。已有连接时默认拒绝。 */
	static FAIToolResponse AddMaterialTextureSample(const TSharedPtr<FJsonObject>& Params);
	static FAIToolResponse SetMaterialTextureParameter(const TSharedPtr<FJsonObject>& Params);
	/** 把已有材质/材质实例赋给当前关卡指定标签 Actor 的网格材质槽，并可保存该关卡 .umap。 */
	static FAIToolResponse SetActorMaterial(const TSharedPtr<FJsonObject>& Params);
	static FAIToolResponse SaveAsset(const TSharedPtr<FJsonObject>& Params);
	static FAIToolResponse CaptureEditorScreenshot(const TSharedPtr<FJsonObject>& Params);
};
