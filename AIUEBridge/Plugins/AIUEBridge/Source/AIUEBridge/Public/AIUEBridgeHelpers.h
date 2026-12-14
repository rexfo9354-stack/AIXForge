#pragma once

#include "CoreMinimal.h"
#include "AIUEBridgeTypes.h"
#include "EdGraph/EdGraphPin.h"

class UBlueprint;

namespace AIUEBridgeHelpers
{
	FString JsonObjectToString(const TSharedPtr<FJsonObject>& Object);
	TSharedPtr<FJsonObject> ParseJsonObject(const FString& JsonString);
	FString GetJsonStringField(const TSharedPtr<FJsonObject>& Params, const FString& FieldName, const FString& DefaultValue = FString());
	bool GetJsonBoolField(const TSharedPtr<FJsonObject>& Params, const FString& FieldName, bool DefaultValue = false);
	double GetJsonNumberField(const TSharedPtr<FJsonObject>& Params, const FString& FieldName, double DefaultValue = 0.0);

	FAIToolResponse MakeSuccess(const TSharedPtr<FJsonObject>& Data, const FString& Message = TEXT(""));
	FAIToolResponse MakeError(const FString& Message);

	FString NormalizeAssetPath(const FString& Path);
	UClass* FindClassByName(const FString& ClassName);
	FEdGraphPinType PinTypeFromString(const FString& TypeName);

	UBlueprint* LoadBlueprintAsset(const FString& AssetPath, FString& OutError);
}
