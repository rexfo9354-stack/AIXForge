#include "AIUEBridgeHelpers.h"

#include "AIUEBridge.h"
#include "AssetRegistry/AssetRegistryModule.h"
#include "Blueprint/BlueprintSupport.h"
#include "EdGraphSchema_K2.h"
#include "Engine/Blueprint.h"
#include "Misc/Paths.h"
#include "Serialization/JsonReader.h"
#include "Serialization/JsonSerializer.h"
#include "Serialization/JsonWriter.h"
#include "UObject/SoftObjectPath.h"

FString AIUEBridgeHelpers::JsonObjectToString(const TSharedPtr<FJsonObject>& Object)
{
	FString Output;
	const TSharedRef<TJsonWriter<>> Writer = TJsonWriterFactory<>::Create(&Output);
	FJsonSerializer::Serialize(Object.ToSharedRef(), Writer);
	return Output;
}

TSharedPtr<FJsonObject> AIUEBridgeHelpers::ParseJsonObject(const FString& JsonString)
{
	TSharedPtr<FJsonObject> Result;
	const TSharedRef<TJsonReader<>> Reader = TJsonReaderFactory<>::Create(JsonString);
	FJsonSerializer::Deserialize(Reader, Result);
	return Result;
}

FString AIUEBridgeHelpers::GetJsonStringField(
	const TSharedPtr<FJsonObject>& Params,
	const FString& FieldName,
	const FString& DefaultValue)
{
	if (!Params.IsValid())
	{
		return DefaultValue;
	}

	FString Value;
	return Params->TryGetStringField(FieldName, Value) ? Value : DefaultValue;
}

bool AIUEBridgeHelpers::GetJsonBoolField(
	const TSharedPtr<FJsonObject>& Params,
	const FString& FieldName,
	const bool DefaultValue)
{
	if (!Params.IsValid())
	{
		return DefaultValue;
	}

	bool Value = DefaultValue;
	return Params->TryGetBoolField(FieldName, Value) ? Value : DefaultValue;
}

double AIUEBridgeHelpers::GetJsonNumberField(
	const TSharedPtr<FJsonObject>& Params,
	const FString& FieldName,
	const double DefaultValue)
{
	if (!Params.IsValid())
	{
		return DefaultValue;
	}

	double Value = DefaultValue;
	return Params->TryGetNumberField(FieldName, Value) ? Value : DefaultValue;
}

FAIToolResponse AIUEBridgeHelpers::MakeSuccess(const TSharedPtr<FJsonObject>& Data, const FString& Message)
{
	FAIToolResponse Response;
	Response.bSuccess = true;
	Response.Message = Message;
	Response.Data = Data;
	return Response;
}

FAIToolResponse AIUEBridgeHelpers::MakeError(const FString& Message)
{
	FAIToolResponse Response;
	Response.bSuccess = false;
	Response.Message = Message;
	return Response;
}

FString AIUEBridgeHelpers::NormalizeAssetPath(const FString& Path)
{
	FString Normalized = Path;
	Normalized.TrimStartAndEndInline();
	Normalized.ReplaceInline(TEXT("\\"), TEXT("/"));

	if (!Normalized.StartsWith(TEXT("/")))
	{
		Normalized = TEXT("/Game/") + Normalized;
	}

	if (!Normalized.EndsWith(TEXT(".uasset")) && !Normalized.Contains(TEXT(".")))
	{
		// Keep package path without object suffix for registry queries.
	}

	return Normalized;
}

UClass* AIUEBridgeHelpers::FindClassByName(const FString& ClassName)
{
	if (ClassName.IsEmpty())
	{
		return nullptr;
	}

	if (UClass* FoundClass = FindObject<UClass>(nullptr, *ClassName))
	{
		return FoundClass;
	}

	if (UClass* LoadedClass = LoadClass<UObject>(nullptr, *ClassName))
	{
		return LoadedClass;
	}

	const FString ShortName = ClassName.Contains(TEXT("."))
		? ClassName.RightChop(ClassName.Find(TEXT("."), ESearchCase::IgnoreCase, ESearchDir::FromEnd) + 1)
		: ClassName;

	if (!ClassName.Contains(TEXT(".")))
	{
		const TArray<FString> ModulePrefixes = { TEXT("/Script/Engine"), TEXT("/Script/CoreUObject"), TEXT("/Script/UMG") };
		for (const FString& Prefix : ModulePrefixes)
		{
			const FString FullPath = FString::Printf(TEXT("%s.%s"), *Prefix, *ShortName);
			if (UClass* PrefixedClass = FindObject<UClass>(nullptr, *FullPath))
			{
				return PrefixedClass;
			}
			if (UClass* LoadedPrefixed = LoadClass<UObject>(nullptr, *FullPath))
			{
				return LoadedPrefixed;
			}
		}
	}

	if (UClass* FoundShort = FindFirstObject<UClass>(*ShortName, EFindFirstObjectOptions::ExactClass))
	{
		return FoundShort;
	}

	return FindFirstObject<UClass>(*ShortName, EFindFirstObjectOptions::NativeFirst);
}

FEdGraphPinType AIUEBridgeHelpers::PinTypeFromString(const FString& TypeName)
{
	FEdGraphPinType PinType;
	const FString Lower = TypeName.ToLower();

	if (Lower == TEXT("bool") || Lower == TEXT("boolean"))
	{
		PinType.PinCategory = UEdGraphSchema_K2::PC_Boolean;
	}
	else if (Lower == TEXT("byte"))
	{
		PinType.PinCategory = UEdGraphSchema_K2::PC_Byte;
	}
	else if (Lower == TEXT("int") || Lower == TEXT("integer"))
	{
		PinType.PinCategory = UEdGraphSchema_K2::PC_Int;
	}
	else if (Lower == TEXT("int64"))
	{
		PinType.PinCategory = UEdGraphSchema_K2::PC_Int64;
	}
	else if (Lower == TEXT("float") || Lower == TEXT("double") || Lower == TEXT("real"))
	{
		PinType.PinCategory = UEdGraphSchema_K2::PC_Real;
		PinType.PinSubCategory = UEdGraphSchema_K2::PC_Double;
	}
	else if (Lower == TEXT("string") || Lower == TEXT("name"))
	{
		PinType.PinCategory = Lower == TEXT("name") ? UEdGraphSchema_K2::PC_Name : UEdGraphSchema_K2::PC_String;
	}
	else if (Lower == TEXT("text"))
	{
		PinType.PinCategory = UEdGraphSchema_K2::PC_Text;
	}
	else if (Lower == TEXT("vector"))
	{
		PinType.PinCategory = UEdGraphSchema_K2::PC_Struct;
		PinType.PinSubCategoryObject = TBaseStructure<FVector>::Get();
	}
	else if (Lower == TEXT("rotator"))
	{
		PinType.PinCategory = UEdGraphSchema_K2::PC_Struct;
		PinType.PinSubCategoryObject = TBaseStructure<FRotator>::Get();
	}
	else if (Lower == TEXT("transform"))
	{
		PinType.PinCategory = UEdGraphSchema_K2::PC_Struct;
		PinType.PinSubCategoryObject = TBaseStructure<FTransform>::Get();
	}
	else
	{
		PinType.PinCategory = UEdGraphSchema_K2::PC_Wildcard;
	}

	return PinType;
}

UBlueprint* AIUEBridgeHelpers::LoadBlueprintAsset(const FString& AssetPath, FString& OutError)
{
	FString ObjectPath = AssetPath;
	ObjectPath.TrimStartAndEndInline();
	ObjectPath.ReplaceInline(TEXT("\\"), TEXT("/"));

	if (!ObjectPath.Contains(TEXT(".")))
	{
		const FString AssetName = FPaths::GetCleanFilename(ObjectPath);
		ObjectPath = FString::Printf(TEXT("%s.%s"), *ObjectPath, *AssetName);
	}

	FSoftObjectPath SoftPath(ObjectPath);
	if (!SoftPath.IsValid())
	{
		OutError = FString::Printf(TEXT("Invalid asset path: %s"), *AssetPath);
		return nullptr;
	}

	UObject* LoadedObject = SoftPath.TryLoad();
	if (!LoadedObject)
	{
		OutError = FString::Printf(TEXT("Failed to load asset: %s"), *AssetPath);
		return nullptr;
	}

	UBlueprint* Blueprint = Cast<UBlueprint>(LoadedObject);
	if (!Blueprint)
	{
		OutError = FString::Printf(TEXT("Asset is not a Blueprint: %s"), *AssetPath);
		return nullptr;
	}

	return Blueprint;
}
