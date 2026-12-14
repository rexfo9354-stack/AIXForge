#include "AIAssetTools.h"

#include "AIUEBridgeHelpers.h"
#include "AssetRegistry/AssetRegistryModule.h"
#include "AssetRegistry/IAssetRegistry.h"

static FAssetData FindAssetDataByPath(const FString& AssetPath)
{
	const FAssetRegistryModule& AssetRegistryModule = FModuleManager::LoadModuleChecked<FAssetRegistryModule>(TEXT("AssetRegistry"));
	IAssetRegistry& AssetRegistry = AssetRegistryModule.Get();

	FAssetData AssetData = AssetRegistry.GetAssetByObjectPath(FSoftObjectPath(AssetPath));
	if (AssetData.IsValid())
	{
		return AssetData;
	}

	FString PackagePath = AssetPath;
	if (PackagePath.Contains(TEXT(".")))
	{
		PackagePath = PackagePath.Left(PackagePath.Find(TEXT(".")));
	}

	TArray<FAssetData> Assets;
	AssetRegistry.GetAssetsByPath(FName(*PackagePath), Assets, true);
	for (const FAssetData& Candidate : Assets)
	{
		if (Candidate.GetSoftObjectPath().ToString().Equals(AssetPath, ESearchCase::IgnoreCase)
			|| Candidate.PackageName.ToString().Equals(PackagePath, ESearchCase::IgnoreCase))
		{
			return Candidate;
		}
	}

	return FAssetData();
}

static TSharedPtr<FJsonObject> AssetDataToJson(const FAssetData& AssetData)
{
	TSharedPtr<FJsonObject> Obj = MakeShared<FJsonObject>();
	Obj->SetStringField(TEXT("name"), AssetData.AssetName.ToString());
	Obj->SetStringField(TEXT("path"), AssetData.GetSoftObjectPath().ToString());
	Obj->SetStringField(TEXT("package"), AssetData.PackageName.ToString());
	Obj->SetStringField(TEXT("class"), AssetData.AssetClassPath.ToString());
	return Obj;
}

FAIToolResponse FAIAssetTools::ListAssets(const TSharedPtr<FJsonObject>& Params)
{
	const FString Path = AIUEBridgeHelpers::NormalizeAssetPath(
		AIUEBridgeHelpers::GetJsonStringField(Params, TEXT("path"), TEXT("/Game")));
	const bool bRecursive = AIUEBridgeHelpers::GetJsonBoolField(Params, TEXT("recursive"), true);
	const FString ClassFilter = AIUEBridgeHelpers::GetJsonStringField(Params, TEXT("class_filter"));

	const FAssetRegistryModule& AssetRegistryModule = FModuleManager::LoadModuleChecked<FAssetRegistryModule>(TEXT("AssetRegistry"));
	IAssetRegistry& AssetRegistry = AssetRegistryModule.Get();

	TArray<FAssetData> AssetList;
	AssetRegistry.GetAssetsByPath(FName(*Path), AssetList, bRecursive);

	TArray<TSharedPtr<FJsonValue>> JsonAssets;
	for (const FAssetData& AssetData : AssetList)
	{
		if (!ClassFilter.IsEmpty() && !AssetData.AssetClassPath.ToString().Contains(ClassFilter))
		{
			continue;
		}

		JsonAssets.Add(MakeShared<FJsonValueObject>(AssetDataToJson(AssetData)));
	}

	TSharedPtr<FJsonObject> Data = MakeShared<FJsonObject>();
	Data->SetStringField(TEXT("path"), Path);
	Data->SetNumberField(TEXT("count"), JsonAssets.Num());
	Data->SetArrayField(TEXT("assets"), JsonAssets);

	return AIUEBridgeHelpers::MakeSuccess(Data);
}

FAIToolResponse FAIAssetTools::GetAssetInfo(const TSharedPtr<FJsonObject>& Params)
{
	const FString AssetPath = AIUEBridgeHelpers::GetJsonStringField(Params, TEXT("asset_path"));
	if (AssetPath.IsEmpty())
	{
		return AIUEBridgeHelpers::MakeError(TEXT("Missing required field: asset_path"));
	}

	const FAssetData AssetData = FindAssetDataByPath(AssetPath);
	if (!AssetData.IsValid())
	{
		return AIUEBridgeHelpers::MakeError(FString::Printf(TEXT("Asset not found: %s"), *AssetPath));
	}

	TSharedPtr<FJsonObject> Data = AssetDataToJson(AssetData);
	Data->SetStringField(TEXT("package_path"), AssetData.PackagePath.ToString());

	FString TagString;
	for (const TPair<FName, FAssetTagValueRef>& TagPair : AssetData.TagsAndValues)
	{
		if (!TagString.IsEmpty())
		{
			TagString += TEXT(", ");
		}
		TagString += FString::Printf(TEXT("%s=%s"), *TagPair.Key.ToString(), *TagPair.Value.AsString());
	}
	Data->SetStringField(TEXT("tags"), TagString);

	return AIUEBridgeHelpers::MakeSuccess(Data);
}

FAIToolResponse FAIAssetTools::SearchAssets(const TSharedPtr<FJsonObject>& Params)
{
	const FString Query = AIUEBridgeHelpers::GetJsonStringField(Params, TEXT("query"));
	if (Query.IsEmpty())
	{
		return AIUEBridgeHelpers::MakeError(TEXT("Missing required field: query"));
	}

	const FString Path = AIUEBridgeHelpers::NormalizeAssetPath(
		AIUEBridgeHelpers::GetJsonStringField(Params, TEXT("path"), TEXT("/Game")));

	const FAssetRegistryModule& AssetRegistryModule = FModuleManager::LoadModuleChecked<FAssetRegistryModule>(TEXT("AssetRegistry"));
	IAssetRegistry& AssetRegistry = AssetRegistryModule.Get();

	TArray<FAssetData> AllAssets;
	AssetRegistry.GetAssetsByPath(FName(*Path), AllAssets, true);

	TArray<TSharedPtr<FJsonValue>> JsonAssets;
	for (const FAssetData& AssetData : AllAssets)
	{
		const FString AssetName = AssetData.AssetName.ToString();
		const FString ObjectPath = AssetData.GetSoftObjectPath().ToString();
		if (!AssetName.Contains(Query) && !ObjectPath.Contains(Query))
		{
			continue;
		}

		JsonAssets.Add(MakeShared<FJsonValueObject>(AssetDataToJson(AssetData)));
	}

	TSharedPtr<FJsonObject> Data = MakeShared<FJsonObject>();
	Data->SetStringField(TEXT("query"), Query);
	Data->SetStringField(TEXT("path"), Path);
	Data->SetNumberField(TEXT("count"), JsonAssets.Num());
	Data->SetArrayField(TEXT("assets"), JsonAssets);

	return AIUEBridgeHelpers::MakeSuccess(Data);
}
