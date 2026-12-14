#pragma once

#include "CoreMinimal.h"
#include "AIUEBridgeTypes.h"

class FAIBlueprintSchemaTools
{
public:
	static FAIToolResponse ScanBlueprintAssets(const TSharedPtr<FJsonObject>& Params);
	static FAIToolResponse ReadBlueprintInterface(const TSharedPtr<FJsonObject>& Params);
	static FAIToolResponse CreateBlueprintInterface(const TSharedPtr<FJsonObject>& Params);
	static FAIToolResponse AddInterfaceFunction(const TSharedPtr<FJsonObject>& Params);
	static FAIToolResponse ExportForCursor(const TSharedPtr<FJsonObject>& Params);
};
