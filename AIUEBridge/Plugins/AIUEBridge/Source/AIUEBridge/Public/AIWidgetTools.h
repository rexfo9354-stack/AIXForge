#pragma once

#include "CoreMinimal.h"
#include "AIUEBridgeTypes.h"

class FAIWidgetTools
{
public:
	static FAIToolResponse CreateWidget(const TSharedPtr<FJsonObject>& Params);
	static FAIToolResponse AddWidgetNode(const TSharedPtr<FJsonObject>& Params);
};
