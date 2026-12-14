#pragma once

#include "CoreMinimal.h"
#include "AIUEBridgeTypes.h"

class FAIGameplayTools
{
public:
	static FAIToolResponse CreateInputAction(const TSharedPtr<FJsonObject>& Params);
	static FAIToolResponse ReadInputAction(const TSharedPtr<FJsonObject>& Params);
	static FAIToolResponse CreateInputMapping(const TSharedPtr<FJsonObject>& Params);
	static FAIToolResponse ReadInputMapping(const TSharedPtr<FJsonObject>& Params);
	static FAIToolResponse AddInputMapping(const TSharedPtr<FJsonObject>& Params);
	/** 从 IMC 删除绑定：指定 key 则 UnmapKey，否则 UnmapAllKeysFromAction */
	static FAIToolResponse RemoveInputMapping(const TSharedPtr<FJsonObject>& Params);
	static FAIToolResponse CreateGameplayTag(const TSharedPtr<FJsonObject>& Params);
	static FAIToolResponse CreateDataTable(const TSharedPtr<FJsonObject>& Params);
	static FAIToolResponse CreateDataAsset(const TSharedPtr<FJsonObject>& Params);
};
