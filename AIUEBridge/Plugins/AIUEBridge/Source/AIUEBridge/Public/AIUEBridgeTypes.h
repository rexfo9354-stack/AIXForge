#pragma once

#include "CoreMinimal.h"
#include "Dom/JsonObject.h"

struct FAIToolRequest
{
	FString ToolName;
	TSharedPtr<FJsonObject> Parameters;
};

struct FAIToolResponse
{
	bool bSuccess = false;
	FString Message;
	TSharedPtr<FJsonObject> Data;
	/** 结构化错误码（PHASE 04 追加，可选；为空时序列化行为与旧版一致）。 */
	FString ErrorCode;

	TSharedPtr<FJsonObject> ToJson() const;
};

using FAIToolHandler = TFunction<FAIToolResponse(const TSharedPtr<FJsonObject>&)>;
