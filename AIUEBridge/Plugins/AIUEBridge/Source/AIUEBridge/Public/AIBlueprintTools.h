#pragma once

#include "CoreMinimal.h"
#include "AIUEBridgeTypes.h"

class FAIBlueprintTools
{
public:
	static FAIToolResponse CreateBlueprint(const TSharedPtr<FJsonObject>& Params);
	static FAIToolResponse ReadBlueprint(const TSharedPtr<FJsonObject>& Params);
	static FAIToolResponse AddComponent(const TSharedPtr<FJsonObject>& Params);
	static FAIToolResponse AddVariable(const TSharedPtr<FJsonObject>& Params);
	static FAIToolResponse AddFunction(const TSharedPtr<FJsonObject>& Params);
	static FAIToolResponse CompileBlueprint(const TSharedPtr<FJsonObject>& Params);
	/** 设置 GameMode 蓝图 Classes 面板默认类（DefaultPawn / PlayerController 等） */
	static FAIToolResponse ConfigureGameMode(const TSharedPtr<FJsonObject>& Params);
	/** 写入项目设置 Maps & Modes 的 GlobalDefaultGameMode（DefaultEngine.ini） */
	static FAIToolResponse SetProjectDefaultGameMode(const TSharedPtr<FJsonObject>& Params);
	/** 写入当前关卡 World Settings 的 GameMode Override，并可保存该关卡 .umap */
	static FAIToolResponse SetLevelGameMode(const TSharedPtr<FJsonObject>& Params);
	/** 在当前 /Game 关卡放置允许列表中的 Actor，并可保存 .umap */
	static FAIToolResponse SpawnLevelActor(const TSharedPtr<FJsonObject>& Params);
	/** 设置蓝图 Class Defaults（CDO）属性，支持 Object/SoftObject/数值/布尔/字符串等 */
	static FAIToolResponse SetBlueprintDefaults(const TSharedPtr<FJsonObject>& Params);
	/** 删除蓝图/关卡蓝图中失效的 CallFunction 等编译错误节点并重新编译保存 */
	static FAIToolResponse FixBrokenGraphNodes(const TSharedPtr<FJsonObject>& Params);
	/** 创建 UserDefinedEnum（可补齐缺失的枚举资产） */
	static FAIToolResponse CreateUserDefinedEnum(const TSharedPtr<FJsonObject>& Params);
	/** 刷新蓝图所有节点引脚（优先于删除坏节点） */
	static FAIToolResponse RefreshBlueprintNodes(const TSharedPtr<FJsonObject>& Params);
	/** 备份蓝图/关卡资产文件 + 导出图 JSON 摘要 */
	static FAIToolResponse BackupBlueprintGraph(const TSharedPtr<FJsonObject>& Params);
	/** 从备份目录恢复蓝图/关卡资产文件 */
	static FAIToolResponse RestoreBlueprintGraph(const TSharedPtr<FJsonObject>& Params);
	/** 向蓝图图中添加节点（call_function / custom_event / variable_get / variable_set） */
	static FAIToolResponse AddGraphNode(const TSharedPtr<FJsonObject>& Params);
	/** 连接两个节点的引脚 */
	static FAIToolResponse ConnectPins(const TSharedPtr<FJsonObject>& Params);
};
