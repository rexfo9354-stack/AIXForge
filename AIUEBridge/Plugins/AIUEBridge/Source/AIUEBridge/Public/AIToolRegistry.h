#pragma once

#include "CoreMinimal.h"
#include "AIUEBridgeTypes.h"

/** 工具元数据（PHASE 04 追加，仅用于 /api/tools 展示，不改变执行语义）。 */
struct FAIToolMetadata
{
	/** read | write | destructive | legacy（旧 35 工具默认 legacy）。 */
	FString RiskLevel = TEXT("legacy");
	bool bRequiresEditor = true;
	bool bRequiresApproval = false;
	int32 TimeoutSeconds = 120;
};

class FAIToolRegistry
{
public:
	static FAIToolRegistry& Get();

	void RegisterTool(const FString& ToolName, const FString& Description, FAIToolHandler Handler);

	/** 注册工具（带元数据，追加式；旧调用不受影响） */
	void RegisterTool(const FString& ToolName, const FString& Description, FAIToolHandler Handler, const FAIToolMetadata& Metadata);
	FAIToolResponse ExecuteTool(const FString& ToolName, const TSharedPtr<FJsonObject>& Parameters) const;
	TSharedPtr<FJsonObject> ListTools() const;
	void RegisterAllTools();

private:
	struct FToolEntry
	{
		FString Name;
		FString Description;
		FAIToolHandler Handler;
		FAIToolMetadata Metadata;
	};

	TArray<FToolEntry> Tools;
	TMap<FString, int32> ToolIndex;
};
