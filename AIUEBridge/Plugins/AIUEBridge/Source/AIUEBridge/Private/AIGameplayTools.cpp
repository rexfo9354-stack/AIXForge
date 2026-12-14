#include "AIGameplayTools.h"

#include "AIUEBridgeHelpers.h"
#include "AssetToolsModule.h"
#include "Engine/DataAsset.h"
#include "Engine/DataTable.h"
#include "Factories/DataAssetFactory.h"
#include "Factories/DataTableFactory.h"
#include "Factories/Factory.h"
#include "AssetRegistry/AssetRegistryModule.h"
#include "GameplayTagContainer.h"
#include "GameplayTagsManager.h"
#include "GameplayTagsSettings.h"
#include "IAssetTools.h"
#include "InputAction.h"
#include "InputActionValue.h"
#include "InputMappingContext.h"
#include "InputModifiers.h"
#include "InputTriggers.h"
#include "Misc/ConfigCacheIni.h"
#include "Misc/FileHelper.h"
#include "Misc/Paths.h"
#include "FileHelpers.h"
#include "UObject/Package.h"

namespace AIGameplayToolsInternal
{
	static FString NormalizeObjectPath(const FString& AssetPath)
	{
		FString ObjectPath = AssetPath;
		ObjectPath.TrimStartAndEndInline();
		ObjectPath.ReplaceInline(TEXT("\\"), TEXT("/"));
		if (!ObjectPath.Contains(TEXT(".")))
		{
			const FString AssetName = FPaths::GetCleanFilename(ObjectPath);
			ObjectPath = FString::Printf(TEXT("%s.%s"), *ObjectPath, *AssetName);
		}
		return ObjectPath;
	}

	static FString ValueTypeToString(EInputActionValueType Type)
	{
		switch (Type)
		{
		case EInputActionValueType::Boolean: return TEXT("Boolean");
		case EInputActionValueType::Axis1D: return TEXT("Axis1D");
		case EInputActionValueType::Axis2D: return TEXT("Axis2D");
		case EInputActionValueType::Axis3D: return TEXT("Axis3D");
		default: return TEXT("Unknown");
		}
	}

	static TSharedPtr<FJsonObject> SerializeObjectClassEntry(const UObject* Obj)
	{
		TSharedPtr<FJsonObject> Entry = MakeShared<FJsonObject>();
		Entry->SetStringField(TEXT("class"), Obj ? Obj->GetClass()->GetName() : TEXT(""));
		return Entry;
	}

	static TArray<TSharedPtr<FJsonValue>> SerializeTriggers(const TArray<TObjectPtr<UInputTrigger>>& Triggers)
	{
		TArray<TSharedPtr<FJsonValue>> Result;
		for (const TObjectPtr<UInputTrigger>& Trigger : Triggers)
		{
			if (Trigger)
			{
				Result.Add(MakeShared<FJsonValueObject>(SerializeObjectClassEntry(Trigger.Get())));
			}
		}
		return Result;
	}

	static TArray<TSharedPtr<FJsonValue>> SerializeModifiers(const TArray<TObjectPtr<UInputModifier>>& Modifiers)
	{
		TArray<TSharedPtr<FJsonValue>> Result;
		for (const TObjectPtr<UInputModifier>& Modifier : Modifiers)
		{
			if (Modifier)
			{
				Result.Add(MakeShared<FJsonValueObject>(SerializeObjectClassEntry(Modifier.Get())));
			}
		}
		return Result;
	}

	static TArray<FString> GetJsonStringArrayField(const TSharedPtr<FJsonObject>& Params, const FString& FieldName)
	{
		TArray<FString> Result;
		const TArray<TSharedPtr<FJsonValue>>* Arr = nullptr;
		if (Params.IsValid() && Params->TryGetArrayField(FieldName, Arr) && Arr)
		{
			for (const TSharedPtr<FJsonValue>& Val : *Arr)
			{
				FString Entry;
				if (Val.IsValid() && Val->TryGetString(Entry))
				{
					Result.Add(Entry);
				}
			}
		}
		return Result;
	}

	static EInputActionValueType ValueTypeFromString(const FString& ValueType)
	{
		if (ValueType.Equals(TEXT("Axis1D"), ESearchCase::IgnoreCase))
		{
			return EInputActionValueType::Axis1D;
		}
		if (ValueType.Equals(TEXT("Axis2D"), ESearchCase::IgnoreCase))
		{
			return EInputActionValueType::Axis2D;
		}
		if (ValueType.Equals(TEXT("Axis3D"), ESearchCase::IgnoreCase))
		{
			return EInputActionValueType::Axis3D;
		}
		return EInputActionValueType::Boolean;
	}

	static UClass* FindInputSubclass(const FString& ClassName, UClass* BaseClass)
	{
		if (ClassName.IsEmpty() || !BaseClass)
		{
			return nullptr;
		}

		if (UClass* FoundClass = AIUEBridgeHelpers::FindClassByName(ClassName))
		{
			if (FoundClass->IsChildOf(BaseClass))
			{
				return FoundClass;
			}
		}

		const FString FullPath = FString::Printf(TEXT("/Script/EnhancedInput.%s"), *ClassName);
		if (UClass* LoadedClass = LoadClass<UObject>(nullptr, *FullPath))
		{
			if (LoadedClass->IsChildOf(BaseClass))
			{
				return LoadedClass;
			}
		}

		return nullptr;
	}

	static bool ParseKey(const FString& KeyName, FKey& OutKey)
	{
		OutKey = FKey(FName(*KeyName));
		return OutKey.IsValid();
	}

	static void ApplyTriggerClasses(UObject* Outer, FEnhancedActionKeyMapping& Mapping, const TArray<FString>& TriggerClasses)
	{
		for (const FString& ClassName : TriggerClasses)
		{
			UClass* TriggerClass = FindInputSubclass(ClassName, UInputTrigger::StaticClass());
			if (!TriggerClass)
			{
				continue;
			}
			UInputTrigger* Trigger = NewObject<UInputTrigger>(Outer, TriggerClass);
			if (Trigger)
			{
				Mapping.Triggers.Add(Trigger);
			}
		}
	}

	static void ApplyModifierClasses(UObject* Outer, FEnhancedActionKeyMapping& Mapping, const TArray<FString>& ModifierClasses)
	{
		for (const FString& ClassName : ModifierClasses)
		{
			UClass* ModifierClass = FindInputSubclass(ClassName, UInputModifier::StaticClass());
			if (!ModifierClass)
			{
				continue;
			}
			UInputModifier* Modifier = NewObject<UInputModifier>(Outer, ModifierClass);
			if (Modifier)
			{
				Mapping.Modifiers.Add(Modifier);
			}
		}
	}

	static void ApplyTriggerClassesToAction(UInputAction* InputAction, const TArray<FString>& TriggerClasses)
	{
		if (!InputAction)
		{
			return;
		}
		for (const FString& ClassName : TriggerClasses)
		{
			UClass* TriggerClass = FindInputSubclass(ClassName, UInputTrigger::StaticClass());
			if (!TriggerClass)
			{
				continue;
			}
			UInputTrigger* Trigger = NewObject<UInputTrigger>(InputAction, TriggerClass);
			if (Trigger)
			{
				InputAction->Triggers.Add(Trigger);
			}
		}
	}

	static void ApplyModifierClassesToAction(UInputAction* InputAction, const TArray<FString>& ModifierClasses)
	{
		if (!InputAction)
		{
			return;
		}
		for (const FString& ClassName : ModifierClasses)
		{
			UClass* ModifierClass = FindInputSubclass(ClassName, UInputModifier::StaticClass());
			if (!ModifierClass)
			{
				continue;
			}
			UInputModifier* Modifier = NewObject<UInputModifier>(InputAction, ModifierClass);
			if (Modifier)
			{
				InputAction->Modifiers.Add(Modifier);
			}
		}
	}

	static bool BindActionToKey(
		UInputMappingContext* MappingContext,
		UInputAction* InputAction,
		const FKey& Key,
		const TArray<FString>& TriggerClasses,
		const TArray<FString>& ModifierClasses,
		FString& OutError)
	{
		if (!MappingContext || !InputAction)
		{
			OutError = TEXT("Invalid mapping context or input action");
			return false;
		}
		if (!Key.IsValid())
		{
			OutError = TEXT("Invalid key");
			return false;
		}

		MappingContext->Modify();
		FEnhancedActionKeyMapping& Mapping = MappingContext->MapKey(InputAction, Key);
		ApplyTriggerClasses(MappingContext, Mapping, TriggerClasses);
		ApplyModifierClasses(MappingContext, Mapping, ModifierClasses);
		MappingContext->MarkPackageDirty();
		return true;
	}

	static UObject* CreateAssetInPackage(
		UClass* AssetClass,
		const FString& Name,
		const FString& PackagePath,
		FString& OutError)
	{
		const FString NormalizedPath = AIUEBridgeHelpers::NormalizeAssetPath(PackagePath);
		const FString AssetPackageName = NormalizedPath / Name;
		const FString ExistingPath = AssetPackageName + TEXT(".") + Name;

		if (FindObject<UObject>(nullptr, *ExistingPath))
		{
			OutError = FString::Printf(TEXT("Asset already exists: %s"), *ExistingPath);
			return nullptr;
		}

		UPackage* Package = CreatePackage(*AssetPackageName);
		if (!Package)
		{
			OutError = TEXT("Failed to create package for asset");
			return nullptr;
		}

		Package->FullyLoad();
		UObject* NewAsset = NewObject<UObject>(
			Package,
			AssetClass,
			FName(*Name),
			RF_Public | RF_Standalone | RF_Transactional);

		if (!NewAsset)
		{
			OutError = TEXT("Failed to create asset object");
			return nullptr;
		}

		FAssetRegistryModule::AssetCreated(NewAsset);
		Package->MarkPackageDirty();
		NewAsset->MarkPackageDirty();
		return NewAsset;
	}

	template<typename TObjectType>
	static TObjectType* LoadAsset(const FString& AssetPath, const TCHAR* ExpectedTypeName, FString& OutError)
	{
		const FString ObjectPath = NormalizeObjectPath(AssetPath);
		FSoftObjectPath SoftPath(ObjectPath);
		if (!SoftPath.IsValid())
		{
			OutError = FString::Printf(TEXT("Invalid asset path: %s"), *AssetPath);
			return nullptr;
		}

		UObject* LoadedObject = SoftPath.TryLoad();
		TObjectType* Asset = Cast<TObjectType>(LoadedObject);
		if (!Asset)
		{
			OutError = FString::Printf(TEXT("Asset is not a %s: %s"), ExpectedTypeName, *AssetPath);
			return nullptr;
		}
		return Asset;
	}
}

FAIToolResponse FAIGameplayTools::CreateInputAction(const TSharedPtr<FJsonObject>& Params)
{
	using namespace AIGameplayToolsInternal;

	const FString Name = AIUEBridgeHelpers::GetJsonStringField(Params, TEXT("name"));
	const FString PackagePath = AIUEBridgeHelpers::NormalizeAssetPath(
		AIUEBridgeHelpers::GetJsonStringField(Params, TEXT("path"), TEXT("/Game/Input")));

	if (Name.IsEmpty())
	{
		return AIUEBridgeHelpers::MakeError(TEXT("Missing required field: name"));
	}

	FString CreateError;
	UObject* NewAsset = CreateAssetInPackage(UInputAction::StaticClass(), Name, PackagePath, CreateError);
	UInputAction* InputAction = Cast<UInputAction>(NewAsset);

	if (!InputAction)
	{
		return AIUEBridgeHelpers::MakeError(CreateError.IsEmpty() ? TEXT("Failed to create Input Action") : CreateError);
	}

	const FString ValueType = AIUEBridgeHelpers::GetJsonStringField(Params, TEXT("value_type"), TEXT("Boolean"));
	InputAction->ValueType = ValueTypeFromString(ValueType);
	InputAction->bConsumeInput = AIUEBridgeHelpers::GetJsonBoolField(Params, TEXT("consume_input"), InputAction->bConsumeInput);
	ApplyTriggerClassesToAction(InputAction, GetJsonStringArrayField(Params, TEXT("triggers")));
	ApplyModifierClassesToAction(InputAction, GetJsonStringArrayField(Params, TEXT("modifiers")));

	InputAction->MarkPackageDirty();

	TSharedPtr<FJsonObject> Data = MakeShared<FJsonObject>();
	Data->SetStringField(TEXT("name"), Name);
	Data->SetStringField(TEXT("path"), InputAction->GetPathName());
	Data->SetStringField(TEXT("value_type"), ValueTypeToString(InputAction->ValueType));
	Data->SetBoolField(TEXT("consume_input"), InputAction->bConsumeInput);

	return AIUEBridgeHelpers::MakeSuccess(Data, TEXT("Input Action created successfully"));
}

FAIToolResponse FAIGameplayTools::ReadInputAction(const TSharedPtr<FJsonObject>& Params)
{
	using namespace AIGameplayToolsInternal;

	const FString AssetPath = AIUEBridgeHelpers::GetJsonStringField(Params, TEXT("asset_path"));
	if (AssetPath.IsEmpty())
	{
		return AIUEBridgeHelpers::MakeError(TEXT("Missing required field: asset_path"));
	}

	FString LoadError;
	UInputAction* InputAction = LoadAsset<UInputAction>(AssetPath, TEXT("Input Action"), LoadError);
	if (!InputAction)
	{
		return AIUEBridgeHelpers::MakeError(LoadError);
	}

	TSharedPtr<FJsonObject> Data = MakeShared<FJsonObject>();
	Data->SetStringField(TEXT("name"), InputAction->GetName());
	Data->SetStringField(TEXT("path"), InputAction->GetPathName());
	Data->SetStringField(TEXT("value_type"), ValueTypeToString(InputAction->ValueType));
	Data->SetBoolField(TEXT("consume_input"), InputAction->bConsumeInput);
	Data->SetArrayField(TEXT("triggers"), SerializeTriggers(InputAction->Triggers));
	Data->SetArrayField(TEXT("modifiers"), SerializeModifiers(InputAction->Modifiers));

	return AIUEBridgeHelpers::MakeSuccess(Data);
}

FAIToolResponse FAIGameplayTools::CreateInputMapping(const TSharedPtr<FJsonObject>& Params)
{
	using namespace AIGameplayToolsInternal;

	const FString Name = AIUEBridgeHelpers::GetJsonStringField(Params, TEXT("name"));
	const FString PackagePath = AIUEBridgeHelpers::NormalizeAssetPath(
		AIUEBridgeHelpers::GetJsonStringField(Params, TEXT("path"), TEXT("/Game/Input")));

	if (Name.IsEmpty())
	{
		return AIUEBridgeHelpers::MakeError(TEXT("Missing required field: name"));
	}

	FString CreateError;
	UObject* NewAsset = CreateAssetInPackage(UInputMappingContext::StaticClass(), Name, PackagePath, CreateError);
	UInputMappingContext* MappingContext = Cast<UInputMappingContext>(NewAsset);

	if (!MappingContext)
	{
		return AIUEBridgeHelpers::MakeError(CreateError.IsEmpty() ? TEXT("Failed to create Input Mapping Context") : CreateError);
	}

	int32 BoundCount = 0;
	const TArray<TSharedPtr<FJsonValue>>* MappingsArray = nullptr;
	if (Params->TryGetArrayField(TEXT("mappings"), MappingsArray) && MappingsArray)
	{
		for (const TSharedPtr<FJsonValue>& MappingValue : *MappingsArray)
		{
			const TSharedPtr<FJsonObject> MappingObj = MappingValue.IsValid() ? MappingValue->AsObject() : nullptr;
			if (!MappingObj.IsValid())
			{
				continue;
			}

			const FString ActionPath = AIUEBridgeHelpers::GetJsonStringField(MappingObj, TEXT("action_path"));
			const FString KeyName = AIUEBridgeHelpers::GetJsonStringField(MappingObj, TEXT("key"));
			if (ActionPath.IsEmpty() || KeyName.IsEmpty())
			{
				continue;
			}

			FString LoadError;
			UInputAction* InputAction = LoadAsset<UInputAction>(ActionPath, TEXT("Input Action"), LoadError);
			if (!InputAction)
			{
				continue;
			}

			FKey Key;
			if (!ParseKey(KeyName, Key))
			{
				continue;
			}

			FString BindError;
			if (BindActionToKey(
				MappingContext,
				InputAction,
				Key,
				GetJsonStringArrayField(MappingObj, TEXT("triggers")),
				GetJsonStringArrayField(MappingObj, TEXT("modifiers")),
				BindError))
			{
				++BoundCount;
			}
		}
	}

	TSharedPtr<FJsonObject> Data = MakeShared<FJsonObject>();
	Data->SetStringField(TEXT("name"), Name);
	Data->SetStringField(TEXT("path"), MappingContext->GetPathName());
	Data->SetNumberField(TEXT("mapping_count"), MappingContext->GetMappings().Num());
	Data->SetNumberField(TEXT("bindings_applied"), BoundCount);

	return AIUEBridgeHelpers::MakeSuccess(
		Data,
		BoundCount > 0
			? TEXT("Input Mapping Context created with bindings")
			: TEXT("Input Mapping Context created successfully"));
}

FAIToolResponse FAIGameplayTools::AddInputMapping(const TSharedPtr<FJsonObject>& Params)
{
	using namespace AIGameplayToolsInternal;

	const FString MappingContextPath = AIUEBridgeHelpers::GetJsonStringField(Params, TEXT("mapping_context_path"));
	const FString ActionPath = AIUEBridgeHelpers::GetJsonStringField(Params, TEXT("action_path"));
	const FString KeyName = AIUEBridgeHelpers::GetJsonStringField(Params, TEXT("key"));

	if (MappingContextPath.IsEmpty() || ActionPath.IsEmpty() || KeyName.IsEmpty())
	{
		return AIUEBridgeHelpers::MakeError(TEXT("Missing required fields: mapping_context_path, action_path, key"));
	}

	FString LoadError;
	UInputMappingContext* MappingContext = LoadAsset<UInputMappingContext>(MappingContextPath, TEXT("Input Mapping Context"), LoadError);
	if (!MappingContext)
	{
		return AIUEBridgeHelpers::MakeError(LoadError);
	}

	UInputAction* InputAction = LoadAsset<UInputAction>(ActionPath, TEXT("Input Action"), LoadError);
	if (!InputAction)
	{
		return AIUEBridgeHelpers::MakeError(LoadError);
	}

	FKey Key;
	if (!ParseKey(KeyName, Key))
	{
		return AIUEBridgeHelpers::MakeError(FString::Printf(TEXT("Invalid key: %s"), *KeyName));
	}

	FString BindError;
	if (!BindActionToKey(
		MappingContext,
		InputAction,
		Key,
		GetJsonStringArrayField(Params, TEXT("triggers")),
		GetJsonStringArrayField(Params, TEXT("modifiers")),
		BindError))
	{
		return AIUEBridgeHelpers::MakeError(BindError);
	}

	TSharedPtr<FJsonObject> Data = MakeShared<FJsonObject>();
	Data->SetStringField(TEXT("mapping_context_path"), MappingContextPath);
	Data->SetStringField(TEXT("action_path"), ActionPath);
	Data->SetStringField(TEXT("key"), Key.ToString());
	Data->SetNumberField(TEXT("mapping_count"), MappingContext->GetMappings().Num());

	return AIUEBridgeHelpers::MakeSuccess(Data, TEXT("Input mapping added successfully"));
}

FAIToolResponse FAIGameplayTools::RemoveInputMapping(const TSharedPtr<FJsonObject>& Params)
{
	using namespace AIGameplayToolsInternal;

	const FString MappingContextPath = AIUEBridgeHelpers::GetJsonStringField(Params, TEXT("mapping_context_path"));
	const FString ActionPath = AIUEBridgeHelpers::GetJsonStringField(Params, TEXT("action_path"));
	const FString KeyName = AIUEBridgeHelpers::GetJsonStringField(Params, TEXT("key"));

	if (MappingContextPath.IsEmpty() || ActionPath.IsEmpty())
	{
		return AIUEBridgeHelpers::MakeError(TEXT("Missing required fields: mapping_context_path, action_path"));
	}

	FString LoadError;
	UInputMappingContext* MappingContext = LoadAsset<UInputMappingContext>(MappingContextPath, TEXT("Input Mapping Context"), LoadError);
	if (!MappingContext)
	{
		return AIUEBridgeHelpers::MakeError(LoadError);
	}

	UInputAction* InputAction = LoadAsset<UInputAction>(ActionPath, TEXT("Input Action"), LoadError);
	if (!InputAction)
	{
		return AIUEBridgeHelpers::MakeError(LoadError);
	}

	const int32 CountBefore = MappingContext->GetMappings().Num();
	int32 MatchedBefore = 0;
	for (const FEnhancedActionKeyMapping& Mapping : MappingContext->GetMappings())
	{
		if (Mapping.Action == InputAction)
		{
			if (KeyName.IsEmpty() || Mapping.Key == FKey(FName(*KeyName)))
			{
				++MatchedBefore;
			}
		}
	}

	MappingContext->Modify();

	if (KeyName.IsEmpty())
	{
		MappingContext->UnmapAllKeysFromAction(InputAction);
	}
	else
	{
		FKey Key;
		if (!ParseKey(KeyName, Key))
		{
			return AIUEBridgeHelpers::MakeError(FString::Printf(TEXT("Invalid key: %s"), *KeyName));
		}
		MappingContext->UnmapKey(InputAction, Key);
	}

	MappingContext->MarkPackageDirty();

	TArray<UPackage*> PackagesToSave;
	PackagesToSave.Add(MappingContext->GetOutermost());
	FEditorFileUtils::PromptForCheckoutAndSave(PackagesToSave, /*bCheckDirty=*/false, /*bPromptToSave=*/false);

	const int32 CountAfter = MappingContext->GetMappings().Num();

	TSharedPtr<FJsonObject> Data = MakeShared<FJsonObject>();
	Data->SetStringField(TEXT("mapping_context_path"), MappingContextPath);
	Data->SetStringField(TEXT("action_path"), ActionPath);
	if (!KeyName.IsEmpty())
	{
		Data->SetStringField(TEXT("key"), KeyName);
	}
	Data->SetNumberField(TEXT("matched_before"), MatchedBefore);
	Data->SetNumberField(TEXT("mapping_count_before"), CountBefore);
	Data->SetNumberField(TEXT("mapping_count_after"), CountAfter);
	Data->SetNumberField(TEXT("removed_count"), CountBefore - CountAfter);

	if (MatchedBefore == 0)
	{
		return AIUEBridgeHelpers::MakeSuccess(Data, TEXT("No matching mapping found (nothing removed)"));
	}

	return AIUEBridgeHelpers::MakeSuccess(Data, TEXT("Input mapping removed successfully"));
}

FAIToolResponse FAIGameplayTools::ReadInputMapping(const TSharedPtr<FJsonObject>& Params)
{
	using namespace AIGameplayToolsInternal;

	const FString AssetPath = AIUEBridgeHelpers::GetJsonStringField(Params, TEXT("asset_path"));
	if (AssetPath.IsEmpty())
	{
		return AIUEBridgeHelpers::MakeError(TEXT("Missing required field: asset_path"));
	}

	FString LoadError;
	UInputMappingContext* MappingContext = LoadAsset<UInputMappingContext>(AssetPath, TEXT("Input Mapping Context"), LoadError);
	if (!MappingContext)
	{
		return AIUEBridgeHelpers::MakeError(LoadError);
	}

	TArray<TSharedPtr<FJsonValue>> MappingsJson;
	for (const FEnhancedActionKeyMapping& Mapping : MappingContext->GetMappings())
	{
		TSharedPtr<FJsonObject> MappingObj = MakeShared<FJsonObject>();
		MappingObj->SetStringField(TEXT("key"), Mapping.Key.ToString());
		MappingObj->SetBoolField(TEXT("ignored"), Mapping.bShouldBeIgnored);

		if (const UInputAction* Action = Mapping.Action.Get())
		{
			MappingObj->SetStringField(TEXT("action_name"), Action->GetName());
			MappingObj->SetStringField(TEXT("action_path"), Action->GetPathName());
			MappingObj->SetStringField(TEXT("action_value_type"), ValueTypeToString(Action->ValueType));
		}
		else
		{
			MappingObj->SetStringField(TEXT("action_name"), TEXT(""));
			MappingObj->SetStringField(TEXT("action_path"), TEXT(""));
		}

		MappingObj->SetArrayField(TEXT("triggers"), SerializeTriggers(Mapping.Triggers));
		MappingObj->SetArrayField(TEXT("modifiers"), SerializeModifiers(Mapping.Modifiers));
		MappingsJson.Add(MakeShared<FJsonValueObject>(MappingObj));
	}

	TSharedPtr<FJsonObject> Data = MakeShared<FJsonObject>();
	Data->SetStringField(TEXT("name"), MappingContext->GetName());
	Data->SetStringField(TEXT("path"), MappingContext->GetPathName());
	Data->SetNumberField(TEXT("mapping_count"), MappingsJson.Num());
	Data->SetArrayField(TEXT("mappings"), MappingsJson);

	return AIUEBridgeHelpers::MakeSuccess(Data);
}

FAIToolResponse FAIGameplayTools::CreateGameplayTag(const TSharedPtr<FJsonObject>& Params)
{
	const FString TagName = AIUEBridgeHelpers::GetJsonStringField(Params, TEXT("tag"));
	if (TagName.IsEmpty())
	{
		return AIUEBridgeHelpers::MakeError(TEXT("Missing required field: tag"));
	}

	UGameplayTagsManager& TagManager = UGameplayTagsManager::Get();

	FText InvalidReason;
	if (!TagManager.IsValidGameplayTagString(TagName, &InvalidReason))
	{
		return AIUEBridgeHelpers::MakeError(FString::Printf(TEXT("Invalid gameplay tag: %s (%s)"), *TagName, *InvalidReason.ToString()));
	}

	FGameplayTag ExistingTag = TagManager.RequestGameplayTag(FName(*TagName), false);
	if (ExistingTag.IsValid())
	{
		TSharedPtr<FJsonObject> ExistingData = MakeShared<FJsonObject>();
		ExistingData->SetStringField(TEXT("tag"), ExistingTag.ToString());
		return AIUEBridgeHelpers::MakeSuccess(ExistingData, TEXT("Gameplay tag already exists"));
	}

#if WITH_EDITOR
	// 运行期 AddNativeGameplayTag 仅允许启动期调用；编辑器内改为写入 DefaultGameplayTags.ini 并刷新标签树。
	UGameplayTagsSettings* Settings = GetMutableDefault<UGameplayTagsSettings>();
	if (!Settings)
	{
		return AIUEBridgeHelpers::MakeError(TEXT("GameplayTagsSettings unavailable"));
	}

	bool bAlreadyInConfig = false;
	for (const FGameplayTagTableRow& Row : Settings->GameplayTagList)
	{
		if (Row.Tag == FName(*TagName))
		{
			bAlreadyInConfig = true;
			break;
		}
	}
	if (!bAlreadyInConfig)
	{
		FGameplayTagTableRow NewRow;
		NewRow.Tag = FName(*TagName);
		NewRow.DevComment = TEXT("Created by AIUEBridge");
		Settings->GameplayTagList.Add(NewRow);
		Settings->SortTags();
	}

	// 写回 Config/DefaultGameplayTags.ini。部分引擎版本上 SaveConfig 会静默跳过落盘，
	// 因此改用官方 CDO 保存接口，并在保存后校验文件内容，缺失时按 ini 数组语法追加。
	const FString ConfigPath = Settings->GetDefaultConfigFilename();
	const FString Section = TEXT("/Script/GameplayTags.GameplayTagsSettings");
	Settings->TryUpdateDefaultConfigFile(ConfigPath, false);
	GConfig->Flush(false, ConfigPath);

	FString ConfigContent;
	if (FFileHelper::LoadFileToString(ConfigContent, *ConfigPath) && !ConfigContent.Contains(TagName))
	{
		GConfig->SetString(
			*Section,
			TEXT("+GameplayTagList"),
			*FString::Printf(TEXT("(Tag=\"%s\",DevComment=\"Created by AIUEBridge\")"), *TagName),
			ConfigPath);
		GConfig->Flush(false, ConfigPath);
	}

	TagManager.EditorRefreshGameplayTagTree();
#else
	FGameplayTag FinalTagRuntime = TagManager.AddNativeGameplayTag(FName(*TagName), TEXT("Created by AIUEBridge"));
	if (!FinalTagRuntime.IsValid())
	{
		return AIUEBridgeHelpers::MakeError(FString::Printf(TEXT("Failed to create gameplay tag: %s"), *TagName));
	}
#endif

	FGameplayTag FinalTag = TagManager.RequestGameplayTag(FName(*TagName), false);
	if (!FinalTag.IsValid())
	{
		return AIUEBridgeHelpers::MakeError(FString::Printf(TEXT("Failed to create gameplay tag: %s"), *TagName));
	}

	TSharedPtr<FJsonObject> Data = MakeShared<FJsonObject>();
	Data->SetStringField(TEXT("tag"), FinalTag.ToString());

	return AIUEBridgeHelpers::MakeSuccess(Data, TEXT("Gameplay tag registered"));
}

FAIToolResponse FAIGameplayTools::CreateDataTable(const TSharedPtr<FJsonObject>& Params)
{
	const FString Name = AIUEBridgeHelpers::GetJsonStringField(Params, TEXT("name"));
	const FString PackagePath = AIUEBridgeHelpers::NormalizeAssetPath(
		AIUEBridgeHelpers::GetJsonStringField(Params, TEXT("path"), TEXT("/Game/Data")));
	const FString RowStructName = AIUEBridgeHelpers::GetJsonStringField(Params, TEXT("row_struct"), TEXT("TableRowBase"));

	if (Name.IsEmpty())
	{
		return AIUEBridgeHelpers::MakeError(TEXT("Missing required field: name"));
	}

	UScriptStruct* RowStruct = FindObject<UScriptStruct>(nullptr, *RowStructName);
	if (!RowStruct)
	{
		RowStruct = LoadObject<UScriptStruct>(nullptr, *RowStructName);
	}
	if (!RowStruct)
	{
		RowStruct = FTableRowBase::StaticStruct();
	}

	FAssetToolsModule& AssetToolsModule = FModuleManager::LoadModuleChecked<FAssetToolsModule>(TEXT("AssetTools"));
	UDataTableFactory* Factory = NewObject<UDataTableFactory>();
	Factory->Struct = RowStruct;

	UObject* NewAsset = AssetToolsModule.Get().CreateAsset(Name, PackagePath, UDataTable::StaticClass(), Factory);
	UDataTable* DataTable = Cast<UDataTable>(NewAsset);

	if (!DataTable)
	{
		return AIUEBridgeHelpers::MakeError(TEXT("Failed to create DataTable"));
	}

	TSharedPtr<FJsonObject> Data = MakeShared<FJsonObject>();
	Data->SetStringField(TEXT("name"), Name);
	Data->SetStringField(TEXT("path"), DataTable->GetPathName());
	Data->SetStringField(TEXT("row_struct"), RowStruct->GetName());

	return AIUEBridgeHelpers::MakeSuccess(Data, TEXT("DataTable created successfully"));
}

FAIToolResponse FAIGameplayTools::CreateDataAsset(const TSharedPtr<FJsonObject>& Params)
{
	const FString Name = AIUEBridgeHelpers::GetJsonStringField(Params, TEXT("name"));
	const FString PackagePath = AIUEBridgeHelpers::NormalizeAssetPath(
		AIUEBridgeHelpers::GetJsonStringField(Params, TEXT("path"), TEXT("/Game/Data")));
	const FString AssetClassName = AIUEBridgeHelpers::GetJsonStringField(Params, TEXT("asset_class"), TEXT("DataAsset"));

	if (Name.IsEmpty())
	{
		return AIUEBridgeHelpers::MakeError(TEXT("Missing required field: name"));
	}

	UClass* AssetClass = AIUEBridgeHelpers::FindClassByName(AssetClassName);
	if (!AssetClass || !AssetClass->IsChildOf(UDataAsset::StaticClass()))
	{
		AssetClass = UDataAsset::StaticClass();
	}

	FAssetToolsModule& AssetToolsModule = FModuleManager::LoadModuleChecked<FAssetToolsModule>(TEXT("AssetTools"));
	UDataAssetFactory* Factory = NewObject<UDataAssetFactory>();
	Factory->DataAssetClass = AssetClass;

	UObject* NewAsset = AssetToolsModule.Get().CreateAsset(Name, PackagePath, AssetClass, Factory);
	UDataAsset* DataAsset = Cast<UDataAsset>(NewAsset);

	if (!DataAsset)
	{
		return AIUEBridgeHelpers::MakeError(TEXT("Failed to create DataAsset"));
	}

	TSharedPtr<FJsonObject> Data = MakeShared<FJsonObject>();
	Data->SetStringField(TEXT("name"), Name);
	Data->SetStringField(TEXT("path"), DataAsset->GetPathName());
	Data->SetStringField(TEXT("asset_class"), AssetClass->GetName());

	return AIUEBridgeHelpers::MakeSuccess(Data, TEXT("DataAsset created successfully"));
}
