#include "AIUEBridgeSettings.h"

UAIUEBridgeSettings::UAIUEBridgeSettings()
{
	CategoryName = TEXT("Plugins");
}

FName UAIUEBridgeSettings::GetCategoryName() const
{
	return FName(TEXT("Plugins"));
}
