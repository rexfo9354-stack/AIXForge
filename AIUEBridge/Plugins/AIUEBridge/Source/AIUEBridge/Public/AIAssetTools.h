#pragma once

#include "CoreMinimal.h"
#include "AIUEBridgeTypes.h"

class FAIAssetTools
{
public:
	static FAIToolResponse ListAssets(const TSharedPtr<FJsonObject>& Params);
	static FAIToolResponse GetAssetInfo(const TSharedPtr<FJsonObject>& Params);
	static FAIToolResponse SearchAssets(const TSharedPtr<FJsonObject>& Params);
};
