#include "AIBlueprintTools.h"

#include "AIUEBridgeHelpers.h"
#include "AssetToolsModule.h"
#include "Components/ActorComponent.h"
#include "EdGraph/EdGraph.h"
#include "EdGraphSchema_K2.h"
#include "Engine/Blueprint.h"
#include "Engine/Level.h"
#include "Engine/LevelScriptBlueprint.h"
#include "Engine/ServerStatReplicator.h"
#include "Engine/SimpleConstructionScript.h"
#include "Engine/SCS_Node.h"
#include "Engine/UserDefinedEnum.h"
#include "Engine/World.h"
#include "Factories/BlueprintFactory.h"
#include "Factories/EnumFactory.h"
#include "FileHelpers.h"
#include "GameFramework/Actor.h"
#include "GameFramework/GameModeBase.h"
#include "GameFramework/GameSession.h"
#include "GameFramework/GameStateBase.h"
#include "GameFramework/HUD.h"
#include "GameFramework/Pawn.h"
#include "GameFramework/PlayerController.h"
#include "GameFramework/PlayerState.h"
#include "GameFramework/SpectatorPawn.h"
#include "GameFramework/WorldSettings.h"
#include "GameMapsSettings.h"
#include "Editor.h"
#include "HAL/FileManager.h"
#include "IAssetTools.h"
#include "K2Node.h"
#include "K2Node_CallFunction.h"
#include "K2Node_CustomEvent.h"
#include "K2Node_VariableGet.h"
#include "K2Node_VariableSet.h"
#include "Kismet2/BlueprintEditorUtils.h"
#include "Kismet2/EnumEditorUtils.h"
#include "Kismet2/KismetEditorUtilities.h"
#include "Misc/FileHelper.h"
#include "Misc/Paths.h"
#include "Misc/PackageName.h"
#include "UObject/SavePackage.h"
#include "UObject/UnrealType.h"

static FString PinTypeToString(const FEdGraphPinType& PinType)
{
	if (PinType.PinCategory == UEdGraphSchema_K2::PC_Boolean) return TEXT("bool");
	if (PinType.PinCategory == UEdGraphSchema_K2::PC_Byte) return TEXT("byte");
	if (PinType.PinCategory == UEdGraphSchema_K2::PC_Int) return TEXT("int");
	if (PinType.PinCategory == UEdGraphSchema_K2::PC_Int64) return TEXT("int64");
	if (PinType.PinCategory == UEdGraphSchema_K2::PC_Real) return TEXT("float");
	if (PinType.PinCategory == UEdGraphSchema_K2::PC_String) return TEXT("string");
	if (PinType.PinCategory == UEdGraphSchema_K2::PC_Name) return TEXT("name");
	if (PinType.PinCategory == UEdGraphSchema_K2::PC_Text) return TEXT("text");
	if (PinType.PinCategory == UEdGraphSchema_K2::PC_Struct && PinType.PinSubCategoryObject.IsValid())
	{
		return PinType.PinSubCategoryObject->GetName();
	}
	return PinType.PinCategory.ToString();
}

static TSharedPtr<FJsonObject> SerializeGraphSummary(UEdGraph* Graph)
{
	TSharedPtr<FJsonObject> GraphObj = MakeShared<FJsonObject>();
	GraphObj->SetStringField(TEXT("name"), Graph->GetName());

	TArray<TSharedPtr<FJsonValue>> Nodes;
	for (UEdGraphNode* Node : Graph->Nodes)
	{
		if (!Node)
		{
			continue;
		}

		TSharedPtr<FJsonObject> NodeObj = MakeShared<FJsonObject>();
		NodeObj->SetStringField(TEXT("title"), Node->GetNodeTitle(ENodeTitleType::ListView).ToString());
		NodeObj->SetStringField(TEXT("class"), Node->GetClass()->GetName());
		Nodes.Add(MakeShared<FJsonValueObject>(NodeObj));
	}
	GraphObj->SetArrayField(TEXT("nodes"), Nodes);
	GraphObj->SetNumberField(TEXT("node_count"), Nodes.Num());
	return GraphObj;
}

FAIToolResponse FAIBlueprintTools::CreateBlueprint(const TSharedPtr<FJsonObject>& Params)
{
	const FString Name = AIUEBridgeHelpers::GetJsonStringField(Params, TEXT("name"));
	const FString PackagePath = AIUEBridgeHelpers::NormalizeAssetPath(
		AIUEBridgeHelpers::GetJsonStringField(Params, TEXT("path"), TEXT("/Game")));
	const FString ParentClassName = AIUEBridgeHelpers::GetJsonStringField(Params, TEXT("parent_class"), TEXT("Actor"));

	if (Name.IsEmpty())
	{
		return AIUEBridgeHelpers::MakeError(TEXT("Missing required field: name"));
	}

	UClass* ParentClass = AIUEBridgeHelpers::FindClassByName(ParentClassName);
	if (!ParentClass)
	{
		ParentClass = AActor::StaticClass();
	}

	UBlueprintFactory* Factory = NewObject<UBlueprintFactory>();
	Factory->ParentClass = ParentClass;

	FAssetToolsModule& AssetToolsModule = FModuleManager::LoadModuleChecked<FAssetToolsModule>(TEXT("AssetTools"));
	UObject* NewAsset = AssetToolsModule.Get().CreateAsset(Name, PackagePath, UBlueprint::StaticClass(), Factory);
	UBlueprint* Blueprint = Cast<UBlueprint>(NewAsset);

	if (!Blueprint)
	{
		return AIUEBridgeHelpers::MakeError(TEXT("Failed to create Blueprint asset"));
	}

	FKismetEditorUtilities::CompileBlueprint(Blueprint);

	TSharedPtr<FJsonObject> Data = MakeShared<FJsonObject>();
	Data->SetStringField(TEXT("name"), Name);
	Data->SetStringField(TEXT("path"), Blueprint->GetPathName());
	Data->SetStringField(TEXT("parent_class"), ParentClass->GetPathName());
	Data->SetStringField(TEXT("object_path"), Blueprint->GetPathName());

	return AIUEBridgeHelpers::MakeSuccess(Data, TEXT("Blueprint created successfully"));
}

FAIToolResponse FAIBlueprintTools::ReadBlueprint(const TSharedPtr<FJsonObject>& Params)
{
	const FString AssetPath = AIUEBridgeHelpers::GetJsonStringField(Params, TEXT("asset_path"));
	if (AssetPath.IsEmpty())
	{
		return AIUEBridgeHelpers::MakeError(TEXT("Missing required field: asset_path"));
	}

	FString LoadError;
	UBlueprint* Blueprint = AIUEBridgeHelpers::LoadBlueprintAsset(AssetPath, LoadError);
	if (!Blueprint)
	{
		return AIUEBridgeHelpers::MakeError(LoadError);
	}

	TSharedPtr<FJsonObject> Data = MakeShared<FJsonObject>();
	Data->SetStringField(TEXT("name"), Blueprint->GetName());
	Data->SetStringField(TEXT("path"), Blueprint->GetPathName());
	Data->SetStringField(TEXT("parent_class"), Blueprint->ParentClass ? Blueprint->ParentClass->GetPathName() : TEXT(""));

	// Components
	TArray<TSharedPtr<FJsonValue>> Components;
	if (Blueprint->SimpleConstructionScript)
	{
		const TArray<USCS_Node*>& AllNodes = Blueprint->SimpleConstructionScript->GetAllNodes();
		for (USCS_Node* Node : AllNodes)
		{
			if (!Node || !Node->ComponentTemplate)
			{
				continue;
			}

			TSharedPtr<FJsonObject> CompObj = MakeShared<FJsonObject>();
			CompObj->SetStringField(TEXT("name"), Node->GetVariableName().ToString());
			CompObj->SetStringField(TEXT("class"), Node->ComponentTemplate->GetClass()->GetName());
			if (Node->ParentComponentOrVariableName != NAME_None)
			{
				CompObj->SetStringField(TEXT("attach_to"), Node->ParentComponentOrVariableName.ToString());
			}
			Components.Add(MakeShared<FJsonValueObject>(CompObj));
		}
	}
	Data->SetArrayField(TEXT("components"), Components);

	// Variables
	TArray<TSharedPtr<FJsonValue>> Variables;
	for (const FBPVariableDescription& Variable : Blueprint->NewVariables)
	{
		TSharedPtr<FJsonObject> VarObj = MakeShared<FJsonObject>();
		VarObj->SetStringField(TEXT("name"), Variable.VarName.ToString());
		VarObj->SetStringField(TEXT("type"), PinTypeToString(Variable.VarType));
		VarObj->SetStringField(TEXT("category"), Variable.Category.ToString());
		Variables.Add(MakeShared<FJsonValueObject>(VarObj));
	}
	Data->SetArrayField(TEXT("variables"), Variables);

	// Functions
	TArray<TSharedPtr<FJsonValue>> Functions;
	for (UEdGraph* FunctionGraph : Blueprint->FunctionGraphs)
	{
		if (!FunctionGraph)
		{
			continue;
		}

		TSharedPtr<FJsonObject> FuncObj = MakeShared<FJsonObject>();
		FuncObj->SetStringField(TEXT("name"), FunctionGraph->GetName());
		FuncObj->SetNumberField(TEXT("node_count"), FunctionGraph->Nodes.Num());
		Functions.Add(MakeShared<FJsonValueObject>(FuncObj));
	}
	Data->SetArrayField(TEXT("functions"), Functions);

	// Event graphs
	TArray<TSharedPtr<FJsonValue>> EventGraphs;
	for (UEdGraph* EventGraph : Blueprint->UbergraphPages)
	{
		if (EventGraph)
		{
			EventGraphs.Add(MakeShared<FJsonValueObject>(SerializeGraphSummary(EventGraph)));
		}
	}
	Data->SetArrayField(TEXT("event_graphs"), EventGraphs);

	// Implemented interfaces
	TArray<TSharedPtr<FJsonValue>> ImplementedInterfaces;
	for (const FBPInterfaceDescription& InterfaceDesc : Blueprint->ImplementedInterfaces)
	{
		TSharedPtr<FJsonObject> IfObj = MakeShared<FJsonObject>();
		IfObj->SetStringField(TEXT("name"), InterfaceDesc.Interface ? InterfaceDesc.Interface->GetName() : TEXT(""));
		IfObj->SetStringField(TEXT("path"), InterfaceDesc.Interface ? InterfaceDesc.Interface->GetPathName() : TEXT(""));
		ImplementedInterfaces.Add(MakeShared<FJsonValueObject>(IfObj));
	}
	Data->SetArrayField(TEXT("implemented_interfaces"), ImplementedInterfaces);
	Data->SetStringField(TEXT("kind"), Blueprint->BlueprintType == BPTYPE_Interface ? TEXT("BlueprintInterface") : TEXT("Blueprint"));

	// Cursor C++ hints
	Data->SetStringField(
		TEXT("cpp_class_skeleton"),
		FString::Printf(
			TEXT("UCLASS(BlueprintType)\nclass A%s : public A%s\n{\n    GENERATED_BODY()\n};"),
			*Blueprint->GetName(),
			Blueprint->ParentClass ? *Blueprint->ParentClass->GetName() : TEXT("Actor")));

	return AIUEBridgeHelpers::MakeSuccess(Data);
}

FAIToolResponse FAIBlueprintTools::AddComponent(const TSharedPtr<FJsonObject>& Params)
{
	const FString AssetPath = AIUEBridgeHelpers::GetJsonStringField(Params, TEXT("asset_path"));
	const FString ComponentClassName = AIUEBridgeHelpers::GetJsonStringField(Params, TEXT("component_class"));
	const FString ComponentName = AIUEBridgeHelpers::GetJsonStringField(Params, TEXT("component_name"));

	if (AssetPath.IsEmpty() || ComponentClassName.IsEmpty() || ComponentName.IsEmpty())
	{
		return AIUEBridgeHelpers::MakeError(TEXT("Missing required fields: asset_path, component_class, component_name"));
	}

	FString LoadError;
	UBlueprint* Blueprint = AIUEBridgeHelpers::LoadBlueprintAsset(AssetPath, LoadError);
	if (!Blueprint)
	{
		return AIUEBridgeHelpers::MakeError(LoadError);
	}

	UClass* ComponentClass = AIUEBridgeHelpers::FindClassByName(ComponentClassName);
	if (!ComponentClass || !ComponentClass->IsChildOf(UActorComponent::StaticClass()))
	{
		return AIUEBridgeHelpers::MakeError(FString::Printf(TEXT("Invalid component class: %s"), *ComponentClassName));
	}

	if (!Blueprint->SimpleConstructionScript)
	{
		return AIUEBridgeHelpers::MakeError(TEXT("Blueprint has no SimpleConstructionScript"));
	}

	Blueprint->Modify();
	USCS_Node* NewNode = Blueprint->SimpleConstructionScript->CreateNode(ComponentClass, FName(*ComponentName));
	if (!NewNode)
	{
		return AIUEBridgeHelpers::MakeError(TEXT("Failed to create component node"));
	}

	Blueprint->SimpleConstructionScript->AddNode(NewNode);

	const FName NewVariableName = NewNode->GetVariableName();
	if (NewVariableName != NAME_None)
	{
		FBlueprintEditorUtils::MarkBlueprintAsStructurallyModified(Blueprint);
	}

	FKismetEditorUtilities::CompileBlueprint(Blueprint);

	TSharedPtr<FJsonObject> Data = MakeShared<FJsonObject>();
	Data->SetStringField(TEXT("asset_path"), AssetPath);
	Data->SetStringField(TEXT("component_name"), ComponentName);
	Data->SetStringField(TEXT("component_class"), ComponentClass->GetName());

	return AIUEBridgeHelpers::MakeSuccess(Data, TEXT("Component added successfully"));
}

FAIToolResponse FAIBlueprintTools::AddVariable(const TSharedPtr<FJsonObject>& Params)
{
	const FString AssetPath = AIUEBridgeHelpers::GetJsonStringField(Params, TEXT("asset_path"));
	const FString VarName = AIUEBridgeHelpers::GetJsonStringField(Params, TEXT("var_name"));
	const FString VarType = AIUEBridgeHelpers::GetJsonStringField(Params, TEXT("var_type"), TEXT("bool"));

	if (AssetPath.IsEmpty() || VarName.IsEmpty())
	{
		return AIUEBridgeHelpers::MakeError(TEXT("Missing required fields: asset_path, var_name"));
	}

	FString LoadError;
	UBlueprint* Blueprint = AIUEBridgeHelpers::LoadBlueprintAsset(AssetPath, LoadError);
	if (!Blueprint)
	{
		return AIUEBridgeHelpers::MakeError(LoadError);
	}

	const FEdGraphPinType PinType = AIUEBridgeHelpers::PinTypeFromString(VarType);
	if (!FBlueprintEditorUtils::AddMemberVariable(Blueprint, FName(*VarName), PinType))
	{
		return AIUEBridgeHelpers::MakeError(TEXT("Failed to add variable to Blueprint"));
	}

	FKismetEditorUtilities::CompileBlueprint(Blueprint);

	TSharedPtr<FJsonObject> Data = MakeShared<FJsonObject>();
	Data->SetStringField(TEXT("asset_path"), AssetPath);
	Data->SetStringField(TEXT("var_name"), VarName);
	Data->SetStringField(TEXT("var_type"), VarType);

	return AIUEBridgeHelpers::MakeSuccess(Data, TEXT("Variable added successfully"));
}

FAIToolResponse FAIBlueprintTools::AddFunction(const TSharedPtr<FJsonObject>& Params)
{
	const FString AssetPath = AIUEBridgeHelpers::GetJsonStringField(Params, TEXT("asset_path"));
	const FString FunctionName = AIUEBridgeHelpers::GetJsonStringField(Params, TEXT("function_name"));

	if (AssetPath.IsEmpty() || FunctionName.IsEmpty())
	{
		return AIUEBridgeHelpers::MakeError(TEXT("Missing required fields: asset_path, function_name"));
	}

	FString LoadError;
	UBlueprint* Blueprint = AIUEBridgeHelpers::LoadBlueprintAsset(AssetPath, LoadError);
	if (!Blueprint)
	{
		return AIUEBridgeHelpers::MakeError(LoadError);
	}

	UEdGraph* NewGraph = FBlueprintEditorUtils::CreateNewGraph(
		Blueprint,
		FName(*FunctionName),
		UEdGraph::StaticClass(),
		UEdGraphSchema_K2::StaticClass());

	if (!NewGraph)
	{
		return AIUEBridgeHelpers::MakeError(TEXT("Failed to create function graph"));
	}

	FBlueprintEditorUtils::AddFunctionGraph<UClass>(Blueprint, NewGraph, true, nullptr);
	FKismetEditorUtilities::CompileBlueprint(Blueprint);

	TSharedPtr<FJsonObject> Data = MakeShared<FJsonObject>();
	Data->SetStringField(TEXT("asset_path"), AssetPath);
	Data->SetStringField(TEXT("function_name"), FunctionName);

	return AIUEBridgeHelpers::MakeSuccess(Data, TEXT("Function added successfully"));
}

FAIToolResponse FAIBlueprintTools::CompileBlueprint(const TSharedPtr<FJsonObject>& Params)
{
	const FString AssetPath = AIUEBridgeHelpers::GetJsonStringField(Params, TEXT("asset_path"));
	if (AssetPath.IsEmpty())
	{
		return AIUEBridgeHelpers::MakeError(TEXT("Missing required field: asset_path"));
	}

	FString LoadError;
	UBlueprint* Blueprint = AIUEBridgeHelpers::LoadBlueprintAsset(AssetPath, LoadError);
	if (!Blueprint)
	{
		return AIUEBridgeHelpers::MakeError(LoadError);
	}

	FKismetEditorUtilities::CompileBlueprint(Blueprint, EBlueprintCompileOptions::None);

	TSharedPtr<FJsonObject> Data = MakeShared<FJsonObject>();
	Data->SetStringField(TEXT("asset_path"), AssetPath);
	Data->SetStringField(TEXT("status"), Blueprint->Status == BS_UpToDate ? TEXT("UpToDate") : TEXT("NeedsFix"));

	return AIUEBridgeHelpers::MakeSuccess(Data, TEXT("Blueprint compiled"));
}

namespace
{
	UClass* ResolveClassOrBlueprintGeneratedClass(const FString& Value, FString& OutError)
	{
		if (Value.IsEmpty())
		{
			return nullptr;
		}

		FString LoadError;
		if (UBlueprint* BP = AIUEBridgeHelpers::LoadBlueprintAsset(Value, LoadError))
		{
			FKismetEditorUtilities::CompileBlueprint(BP);
			if (BP->GeneratedClass)
			{
				return BP->GeneratedClass;
			}
			OutError = FString::Printf(TEXT("Blueprint has no GeneratedClass: %s"), *Value);
			return nullptr;
		}

		if (UClass* Found = AIUEBridgeHelpers::FindClassByName(Value))
		{
			return Found;
		}

		// /Game/BP_Pawn -> /Game/BP_Pawn.BP_Pawn_C
		FString ObjectPath = Value;
		ObjectPath.ReplaceInline(TEXT("\\"), TEXT("/"));
		if (!ObjectPath.Contains(TEXT(".")))
		{
			const FString AssetName = FPaths::GetCleanFilename(ObjectPath);
			ObjectPath = FString::Printf(TEXT("%s.%s_C"), *ObjectPath, *AssetName);
		}
		else if (!ObjectPath.EndsWith(TEXT("_C")))
		{
			ObjectPath += TEXT("_C");
		}

		if (UClass* Loaded = LoadClass<UObject>(nullptr, *ObjectPath))
		{
			return Loaded;
		}

		OutError = FString::Printf(TEXT("Cannot resolve class: %s"), *Value);
		return nullptr;
	}

	bool ResolveOptionalClass(
		const TSharedPtr<FJsonObject>& Params,
		const TCHAR* FieldName,
		UClass* RequiredBase,
		UClass*& OutClass,
		TSharedPtr<FJsonObject>& Applied,
		FString& OutError)
	{
		OutClass = nullptr;
		const FString Value = AIUEBridgeHelpers::GetJsonStringField(Params, FieldName);
		if (Value.IsEmpty())
		{
			return true;
		}

		UClass* Resolved = ResolveClassOrBlueprintGeneratedClass(Value, OutError);
		if (!Resolved)
		{
			OutError = FString::Printf(TEXT("%s: %s"), FieldName, *OutError);
			return false;
		}
		if (RequiredBase && !Resolved->IsChildOf(RequiredBase))
		{
			OutError = FString::Printf(
				TEXT("%s must be a subclass of %s (got %s)"),
				FieldName,
				*RequiredBase->GetName(),
				*Resolved->GetName());
			return false;
		}

		OutClass = Resolved;
		Applied->SetStringField(FieldName, Resolved->GetPathName());
		return true;
	}
}

FAIToolResponse FAIBlueprintTools::ConfigureGameMode(const TSharedPtr<FJsonObject>& Params)
{
	const FString AssetPath = AIUEBridgeHelpers::GetJsonStringField(Params, TEXT("asset_path"));
	if (AssetPath.IsEmpty())
	{
		return AIUEBridgeHelpers::MakeError(TEXT("Missing required field: asset_path"));
	}

	FString LoadError;
	UBlueprint* Blueprint = AIUEBridgeHelpers::LoadBlueprintAsset(AssetPath, LoadError);
	if (!Blueprint)
	{
		return AIUEBridgeHelpers::MakeError(LoadError);
	}

	if (!Blueprint->ParentClass || !Blueprint->ParentClass->IsChildOf(AGameModeBase::StaticClass()))
	{
		return AIUEBridgeHelpers::MakeError(TEXT("asset_path must be a GameMode / GameModeBase Blueprint"));
	}

	FKismetEditorUtilities::CompileBlueprint(Blueprint);
	if (!Blueprint->GeneratedClass)
	{
		return AIUEBridgeHelpers::MakeError(TEXT("GameMode Blueprint has no GeneratedClass after compile"));
	}

	AGameModeBase* GameModeCDO = Cast<AGameModeBase>(Blueprint->GeneratedClass->GetDefaultObject());
	if (!GameModeCDO)
	{
		return AIUEBridgeHelpers::MakeError(TEXT("Failed to get GameMode CDO"));
	}

	Blueprint->Modify();
	GameModeCDO->Modify();

	TSharedPtr<FJsonObject> Applied = MakeShared<FJsonObject>();
	FString ResolveError;
	UClass* ResolvedClass = nullptr;

	if (!ResolveOptionalClass(Params, TEXT("game_session_class"), AGameSession::StaticClass(), ResolvedClass, Applied, ResolveError))
	{
		return AIUEBridgeHelpers::MakeError(ResolveError);
	}
	if (ResolvedClass)
	{
		GameModeCDO->GameSessionClass = ResolvedClass;
	}

	if (!ResolveOptionalClass(Params, TEXT("game_state_class"), AGameStateBase::StaticClass(), ResolvedClass, Applied, ResolveError))
	{
		return AIUEBridgeHelpers::MakeError(ResolveError);
	}
	if (ResolvedClass)
	{
		GameModeCDO->GameStateClass = ResolvedClass;
	}

	if (!ResolveOptionalClass(Params, TEXT("player_controller_class"), APlayerController::StaticClass(), ResolvedClass, Applied, ResolveError))
	{
		return AIUEBridgeHelpers::MakeError(ResolveError);
	}
	if (ResolvedClass)
	{
		GameModeCDO->PlayerControllerClass = ResolvedClass;
	}

	if (!ResolveOptionalClass(Params, TEXT("player_state_class"), APlayerState::StaticClass(), ResolvedClass, Applied, ResolveError))
	{
		return AIUEBridgeHelpers::MakeError(ResolveError);
	}
	if (ResolvedClass)
	{
		GameModeCDO->PlayerStateClass = ResolvedClass;
	}

	if (!ResolveOptionalClass(Params, TEXT("hud_class"), AHUD::StaticClass(), ResolvedClass, Applied, ResolveError))
	{
		return AIUEBridgeHelpers::MakeError(ResolveError);
	}
	if (ResolvedClass)
	{
		GameModeCDO->HUDClass = ResolvedClass;
	}

	if (!ResolveOptionalClass(Params, TEXT("default_pawn_class"), APawn::StaticClass(), ResolvedClass, Applied, ResolveError))
	{
		return AIUEBridgeHelpers::MakeError(ResolveError);
	}
	if (ResolvedClass)
	{
		GameModeCDO->DefaultPawnClass = ResolvedClass;
	}

	if (!ResolveOptionalClass(Params, TEXT("spectator_class"), ASpectatorPawn::StaticClass(), ResolvedClass, Applied, ResolveError))
	{
		return AIUEBridgeHelpers::MakeError(ResolveError);
	}
	if (ResolvedClass)
	{
		GameModeCDO->SpectatorClass = ResolvedClass;
	}

	if (!ResolveOptionalClass(Params, TEXT("replay_spectator_player_controller_class"), APlayerController::StaticClass(), ResolvedClass, Applied, ResolveError))
	{
		return AIUEBridgeHelpers::MakeError(ResolveError);
	}
	if (ResolvedClass)
	{
		GameModeCDO->ReplaySpectatorPlayerControllerClass = ResolvedClass;
	}

	if (!ResolveOptionalClass(Params, TEXT("server_stat_replicator_class"), AServerStatReplicator::StaticClass(), ResolvedClass, Applied, ResolveError))
	{
		return AIUEBridgeHelpers::MakeError(ResolveError);
	}
	if (ResolvedClass)
	{
		GameModeCDO->ServerStatReplicatorClass = ResolvedClass;
	}

	FBlueprintEditorUtils::MarkBlueprintAsModified(Blueprint);
	FKismetEditorUtilities::CompileBlueprint(Blueprint);

	TArray<UPackage*> PackagesToSave;
	PackagesToSave.Add(Blueprint->GetOutermost());
	FEditorFileUtils::PromptForCheckoutAndSave(PackagesToSave, /*bCheckDirty=*/false, /*bPromptToSave=*/false);

	TSharedPtr<FJsonObject> Data = MakeShared<FJsonObject>();
	Data->SetStringField(TEXT("asset_path"), Blueprint->GetPathName());
	Data->SetObjectField(TEXT("applied"), Applied);

	return AIUEBridgeHelpers::MakeSuccess(Data, TEXT("GameMode class defaults configured"));
}

FAIToolResponse FAIBlueprintTools::SetProjectDefaultGameMode(const TSharedPtr<FJsonObject>& Params)
{
	const FString GameModePath = AIUEBridgeHelpers::GetJsonStringField(Params, TEXT("game_mode_path"));
	if (GameModePath.IsEmpty())
	{
		return AIUEBridgeHelpers::MakeError(TEXT("Missing required field: game_mode_path"));
	}

	FString ResolveError;
	UClass* GameModeClass = ResolveClassOrBlueprintGeneratedClass(GameModePath, ResolveError);
	if (!GameModeClass)
	{
		return AIUEBridgeHelpers::MakeError(ResolveError);
	}
	if (!GameModeClass->IsChildOf(AGameModeBase::StaticClass()))
	{
		return AIUEBridgeHelpers::MakeError(
			FString::Printf(TEXT("game_mode_path must be a GameModeBase subclass (got %s)"), *GameModeClass->GetName()));
	}

	const FString SoftClassPath = GameModeClass->GetPathName();
	UGameMapsSettings::SetGlobalDefaultGameMode(SoftClassPath);

	UGameMapsSettings* Settings = GetMutableDefault<UGameMapsSettings>();
	if (!Settings)
	{
		return AIUEBridgeHelpers::MakeError(TEXT("Failed to get GameMapsSettings"));
	}

	const FString GameDefaultMap = AIUEBridgeHelpers::GetJsonStringField(Params, TEXT("game_default_map"));
	if (!GameDefaultMap.IsEmpty())
	{
		UGameMapsSettings::SetGameDefaultMap(GameDefaultMap);
	}

	Settings->SaveConfig();

	TSharedPtr<FJsonObject> Data = MakeShared<FJsonObject>();
	Data->SetStringField(TEXT("global_default_game_mode"), UGameMapsSettings::GetGlobalDefaultGameMode());
	Data->SetStringField(TEXT("game_default_map"), Settings->GetGameDefaultMap());
	Data->SetStringField(TEXT("resolved_class"), SoftClassPath);

	return AIUEBridgeHelpers::MakeSuccess(Data, TEXT("Project Maps & Modes default GameMode updated"));
}

namespace
{
	FAIToolResponse MakeCodedToolError(
		const FString& ErrorCode,
		const FString& Message,
		const TSharedPtr<FJsonObject>& Data = nullptr)
	{
		FAIToolResponse Response;
		Response.bSuccess = false;
		Response.ErrorCode = ErrorCode;
		Response.Message = Message;
		Response.Data = Data;
		return Response;
	}
}

FAIToolResponse FAIBlueprintTools::SetLevelGameMode(const TSharedPtr<FJsonObject>& Params)
{
	const FString GameModePath = AIUEBridgeHelpers::GetJsonStringField(Params, TEXT("game_mode_path"));
	if (GameModePath.IsEmpty())
	{
		return MakeCodedToolError(TEXT("VALIDATION_ERROR"), TEXT("Missing required field: game_mode_path"));
	}

	const bool bOverwrite = AIUEBridgeHelpers::GetJsonBoolField(Params, TEXT("overwrite"), false);
	const bool bSave = AIUEBridgeHelpers::GetJsonBoolField(Params, TEXT("save"), true);

	FString ResolveError;
	UClass* GameModeClass = ResolveClassOrBlueprintGeneratedClass(GameModePath, ResolveError);
	if (!GameModeClass)
	{
		return MakeCodedToolError(TEXT("VALIDATION_ERROR"), ResolveError);
	}
	if (!GameModeClass->IsChildOf(AGameModeBase::StaticClass()))
	{
		return MakeCodedToolError(
			TEXT("VALIDATION_ERROR"),
			FString::Printf(TEXT("game_mode_path must be a GameModeBase subclass (got %s)"), *GameModeClass->GetName()));
	}

	if (!GEditor)
	{
		return MakeCodedToolError(TEXT("NO_EDITOR_WORLD"), TEXT("Editor is not available"));
	}

	UWorld* World = GEditor->GetEditorWorldContext().World();
	if (!World)
	{
		return MakeCodedToolError(TEXT("NO_EDITOR_WORLD"), TEXT("No editor world is open"));
	}

	AWorldSettings* WorldSettings = World->GetWorldSettings(/*bCheckStreamingPersistent=*/false, /*bChecked=*/false);
	if (!WorldSettings)
	{
		return MakeCodedToolError(TEXT("NO_EDITOR_WORLD"), TEXT("Current level has no World Settings"));
	}

	UPackage* Package = World->GetOutermost();
	if (!Package)
	{
		return MakeCodedToolError(TEXT("LEVEL_OUTSIDE_CONTENT"), TEXT("Current level has no package"));
	}

	FString PackageName = Package->GetName();
	if (!PackageName.StartsWith(TEXT("/")))
	{
		PackageName = Package->GetPathName();
	}
	if (!PackageName.StartsWith(TEXT("/Game/")))
	{
		return MakeCodedToolError(
			TEXT("LEVEL_OUTSIDE_CONTENT"),
			FString::Printf(TEXT("Current level package %s is not a project map under /Game"), *PackageName));
	}
	if (!Package->ContainsMap())
	{
		return MakeCodedToolError(
			TEXT("LEVEL_OUTSIDE_CONTENT"),
			FString::Printf(TEXT("Current level package %s is not a map"), *PackageName));
	}

	FString MapFilename;
	if (!FPackageName::TryConvertLongPackageNameToFilename(PackageName, MapFilename, FPackageName::GetMapPackageExtension()))
	{
		return MakeCodedToolError(
			TEXT("LEVEL_OUTSIDE_CONTENT"),
			FString::Printf(TEXT("Cannot resolve a .umap path for %s"), *PackageName));
	}

	const FString ContentDir = FPaths::ConvertRelativePathToFull(FPaths::ProjectContentDir());
	const FString FullMapFilename = FPaths::ConvertRelativePathToFull(MapFilename);
	if (!FPaths::IsUnderDirectory(FullMapFilename, ContentDir))
	{
		return MakeCodedToolError(
			TEXT("LEVEL_OUTSIDE_CONTENT"),
			FString::Printf(TEXT("Refusing to write a map outside the project Content directory: %s"), *FullMapFilename));
	}

	UClass* Existing = WorldSettings->DefaultGameMode;
	const FString PreviousPath = Existing ? Existing->GetPathName() : FString();
	const FString ResolvedPath = GameModeClass->GetPathName();

	TSharedPtr<FJsonObject> Data = MakeShared<FJsonObject>();
	Data->SetStringField(TEXT("package"), PackageName);
	Data->SetStringField(TEXT("map_file"), FullMapFilename);
	Data->SetStringField(TEXT("previous_game_mode"), PreviousPath);
	Data->SetStringField(TEXT("game_mode"), ResolvedPath);
	Data->SetBoolField(TEXT("overwrite"), bOverwrite);

	if (Existing && Existing != GameModeClass && !bOverwrite)
	{
		Data->SetBoolField(TEXT("changed"), false);
		Data->SetBoolField(TEXT("saved"), false);
		return MakeCodedToolError(
			TEXT("LEVEL_GAMEMODE_ALREADY_SET"),
			FString::Printf(
				TEXT("Current level already has a GameMode Override (%s); pass overwrite=true to replace it"),
				*PreviousPath),
			Data);
	}

	const bool bChanged = Existing != GameModeClass;
	if (bChanged)
	{
		WorldSettings->Modify();
		WorldSettings->DefaultGameMode = GameModeClass;
		if (FProperty* Property = AWorldSettings::StaticClass()->FindPropertyByName(
			GET_MEMBER_NAME_CHECKED(AWorldSettings, DefaultGameMode)))
		{
			FPropertyChangedEvent PropertyEvent(Property);
			WorldSettings->PostEditChangeProperty(PropertyEvent);
		}
		Package->MarkPackageDirty();
	}

	bool bSaved = false;
	if (bChanged && bSave)
	{
		TArray<UPackage*> PackagesToSave;
		PackagesToSave.Add(Package);
		const FEditorFileUtils::EPromptReturnCode SaveCode =
			FEditorFileUtils::PromptForCheckoutAndSave(PackagesToSave, /*bCheckDirty=*/false, /*bPromptToSave=*/false);
		bSaved = SaveCode == FEditorFileUtils::PR_Success && IFileManager::Get().FileExists(*FullMapFilename);
		if (!bSaved)
		{
			Data->SetBoolField(TEXT("changed"), true);
			Data->SetBoolField(TEXT("saved"), false);
			return MakeCodedToolError(
				TEXT("SAVE_FAILED"),
				TEXT("World Settings were updated in memory, but saving the current map failed"),
				Data);
		}
	}

	Data->SetBoolField(TEXT("changed"), bChanged);
	Data->SetBoolField(TEXT("saved"), bSaved);
	const FString Message = bChanged
		? TEXT("Current level GameMode Override updated")
		: TEXT("Current level GameMode Override already matches");
	return AIUEBridgeHelpers::MakeSuccess(Data, Message);
}

FAIToolResponse FAIBlueprintTools::SpawnLevelActor(const TSharedPtr<FJsonObject>& Params)
{
	const FString RequestedClass = AIUEBridgeHelpers::GetJsonStringField(Params, TEXT("actor_class"), TEXT("Actor"));
	const FString ActorLabel = AIUEBridgeHelpers::GetJsonStringField(Params, TEXT("actor_label"));
	const bool bOverwrite = AIUEBridgeHelpers::GetJsonBoolField(Params, TEXT("overwrite"), false);
	const bool bSave = AIUEBridgeHelpers::GetJsonBoolField(Params, TEXT("save"), true);
	const FVector Location(
		AIUEBridgeHelpers::GetJsonNumberField(Params, TEXT("x"), 0.0),
		AIUEBridgeHelpers::GetJsonNumberField(Params, TEXT("y"), 0.0),
		AIUEBridgeHelpers::GetJsonNumberField(Params, TEXT("z"), 0.0));

	if (ActorLabel.IsEmpty())
	{
		return MakeCodedToolError(TEXT("VALIDATION_ERROR"), TEXT("Missing required field: actor_label"));
	}

	UClass* ActorClass = AIUEBridgeHelpers::FindClassByName(RequestedClass);
	const TSet<FString> Allowed = {
		TEXT("Actor"), TEXT("StaticMeshActor"), TEXT("PlayerStart"), TEXT("TargetPoint")
	};
	if (!ActorClass || !ActorClass->IsChildOf(AActor::StaticClass()) || !Allowed.Contains(ActorClass->GetName()))
	{
		return MakeCodedToolError(
			TEXT("VALIDATION_ERROR"),
			TEXT("actor_class must be Actor, StaticMeshActor, PlayerStart or TargetPoint"));
	}

	if (!GEditor)
	{
		return MakeCodedToolError(TEXT("NO_EDITOR_WORLD"), TEXT("Editor is not available"));
	}
	UWorld* World = GEditor->GetEditorWorldContext().World();
	if (!World || !World->PersistentLevel)
	{
		return MakeCodedToolError(TEXT("NO_EDITOR_WORLD"), TEXT("No editor world is open"));
	}
	UPackage* Package = World->GetOutermost();
	FString PackageName = Package ? Package->GetName() : FString();
	if (!PackageName.StartsWith(TEXT("/")))
	{
		PackageName = Package ? Package->GetPathName() : FString();
	}
	if (!Package || !PackageName.StartsWith(TEXT("/Game/")) || !Package->ContainsMap())
	{
		return MakeCodedToolError(
			TEXT("LEVEL_OUTSIDE_CONTENT"),
			FString::Printf(TEXT("Current level package %s is not a project map under /Game"), *PackageName));
	}
	FString MapFilename;
	if (!FPackageName::TryConvertLongPackageNameToFilename(PackageName, MapFilename, FPackageName::GetMapPackageExtension()))
	{
		return MakeCodedToolError(TEXT("LEVEL_OUTSIDE_CONTENT"), FString::Printf(TEXT("Cannot resolve a .umap path for %s"), *PackageName));
	}
	const FString FullMapFilename = FPaths::ConvertRelativePathToFull(MapFilename);
	const FString ContentDir = FPaths::ConvertRelativePathToFull(FPaths::ProjectContentDir());
	if (!FPaths::IsUnderDirectory(FullMapFilename, ContentDir))
	{
		return MakeCodedToolError(TEXT("LEVEL_OUTSIDE_CONTENT"), FString::Printf(TEXT("Refusing to write a map outside the project Content directory: %s"), *FullMapFilename));
	}

	AActor* Existing = nullptr;
	for (AActor* Actor : World->PersistentLevel->Actors)
	{
		if (Actor && Actor->GetActorLabel() == ActorLabel)
		{
			Existing = Actor;
			break;
		}
	}
	TSharedPtr<FJsonObject> Data = MakeShared<FJsonObject>();
	Data->SetStringField(TEXT("package"), PackageName);
	Data->SetStringField(TEXT("map_file"), FullMapFilename);
	Data->SetStringField(TEXT("actor_label"), ActorLabel);
	Data->SetStringField(TEXT("actor_class"), ActorClass->GetPathName());
	if (Existing && !bOverwrite)
	{
		Data->SetBoolField(TEXT("changed"), false);
		Data->SetBoolField(TEXT("saved"), false);
		return MakeCodedToolError(
			TEXT("LEVEL_ACTOR_ALREADY_SET"),
			FString::Printf(TEXT("Current level already has an actor labeled %s; pass overwrite=true to replace it"), *ActorLabel),
			Data);
	}

	AActor* Spawned = Existing;
	bool bCreated = false;
	if (Existing && Existing->GetClass() != ActorClass)
	{
		World->EditorDestroyActor(Existing, true);
		Spawned = nullptr;
	}
	if (!Spawned)
	{
		FActorSpawnParameters SpawnParams;
		SpawnParams.OverrideLevel = World->PersistentLevel;
		SpawnParams.SpawnCollisionHandlingOverride = ESpawnActorCollisionHandlingMethod::AlwaysSpawn;
		SpawnParams.ObjectFlags = RF_Transactional;
		Spawned = World->SpawnActor<AActor>(ActorClass, FTransform(FRotator::ZeroRotator, Location), SpawnParams);
		bCreated = Spawned != nullptr;
	}
	else
	{
		Spawned->Modify();
		Spawned->SetActorLocation(Location);
	}
	if (!Spawned)
	{
		return MakeCodedToolError(TEXT("SPAWN_FAILED"), TEXT("Failed to spawn actor in the current level"));
	}
	Spawned->SetActorLabel(ActorLabel);
	Package->MarkPackageDirty();

	bool bSaved = false;
	if (bSave)
	{
		TArray<UPackage*> PackagesToSave;
		PackagesToSave.Add(Package);
		const FEditorFileUtils::EPromptReturnCode SaveCode =
			FEditorFileUtils::PromptForCheckoutAndSave(PackagesToSave, false, false);
		bSaved = SaveCode == FEditorFileUtils::PR_Success && IFileManager::Get().FileExists(*FullMapFilename);
		if (!bSaved)
		{
			Data->SetBoolField(TEXT("changed"), true);
			Data->SetBoolField(TEXT("saved"), false);
			return MakeCodedToolError(TEXT("SAVE_FAILED"), TEXT("Actor was placed, but saving the current map failed"), Data);
		}
	}
	Data->SetBoolField(TEXT("created"), bCreated);
	Data->SetBoolField(TEXT("changed"), true);
	Data->SetBoolField(TEXT("saved"), bSaved);
	Data->SetNumberField(TEXT("x"), Location.X);
	Data->SetNumberField(TEXT("y"), Location.Y);
	Data->SetNumberField(TEXT("z"), Location.Z);
	return AIUEBridgeHelpers::MakeSuccess(Data, bCreated ? TEXT("Actor placed in the current level") : TEXT("Existing actor moved"));
}

namespace
{
	FString NormalizeObjectAssetPath(const FString& AssetPath)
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

	bool SetCDOPropertyFromJson(
		UObject* CDO,
		const FString& PropertyName,
		const TSharedPtr<FJsonValue>& JsonValue,
		FString& OutAppliedValue,
		FString& OutError)
	{
		if (!CDO || PropertyName.IsEmpty() || !JsonValue.IsValid())
		{
			OutError = TEXT("Invalid CDO/property/value");
			return false;
		}

		FProperty* Property = CDO->GetClass()->FindPropertyByName(FName(*PropertyName));
		if (!Property)
		{
			OutError = FString::Printf(TEXT("Property not found on CDO: %s"), *PropertyName);
			return false;
		}

		void* ValuePtr = Property->ContainerPtrToValuePtr<void>(CDO);

		if (FBoolProperty* BoolProp = CastField<FBoolProperty>(Property))
		{
			bool bValue = false;
			if (!JsonValue->TryGetBool(bValue))
			{
				FString AsString;
				if (JsonValue->TryGetString(AsString))
				{
					bValue = AsString.ToBool();
				}
				else
				{
					OutError = FString::Printf(TEXT("%s expects bool"), *PropertyName);
					return false;
				}
			}
			BoolProp->SetPropertyValue(ValuePtr, bValue);
			OutAppliedValue = bValue ? TEXT("true") : TEXT("false");
			return true;
		}

		if (FIntProperty* IntProp = CastField<FIntProperty>(Property))
		{
			int32 IntValue = 0;
			double NumberValue = 0.0;
			if (JsonValue->TryGetNumber(NumberValue))
			{
				IntValue = static_cast<int32>(NumberValue);
			}
			else
			{
				FString AsString;
				if (!JsonValue->TryGetString(AsString) || !AsString.IsNumeric())
				{
					OutError = FString::Printf(TEXT("%s expects int"), *PropertyName);
					return false;
				}
				IntValue = FCString::Atoi(*AsString);
			}
			IntProp->SetPropertyValue(ValuePtr, IntValue);
			OutAppliedValue = FString::FromInt(IntValue);
			return true;
		}

		if (FFloatProperty* FloatProp = CastField<FFloatProperty>(Property))
		{
			double NumberValue = 0.0;
			if (!JsonValue->TryGetNumber(NumberValue))
			{
				FString AsString;
				if (!JsonValue->TryGetString(AsString))
				{
					OutError = FString::Printf(TEXT("%s expects float"), *PropertyName);
					return false;
				}
				NumberValue = FCString::Atod(*AsString);
			}
			FloatProp->SetPropertyValue(ValuePtr, static_cast<float>(NumberValue));
			OutAppliedValue = FString::SanitizeFloat(static_cast<float>(NumberValue));
			return true;
		}

		if (FDoubleProperty* DoubleProp = CastField<FDoubleProperty>(Property))
		{
			double NumberValue = 0.0;
			if (!JsonValue->TryGetNumber(NumberValue))
			{
				FString AsString;
				if (!JsonValue->TryGetString(AsString))
				{
					OutError = FString::Printf(TEXT("%s expects double"), *PropertyName);
					return false;
				}
				NumberValue = FCString::Atod(*AsString);
			}
			DoubleProp->SetPropertyValue(ValuePtr, NumberValue);
			OutAppliedValue = FString::SanitizeFloat(NumberValue);
			return true;
		}

		if (FStrProperty* StrProp = CastField<FStrProperty>(Property))
		{
			FString StringValue;
			if (!JsonValue->TryGetString(StringValue))
			{
				OutError = FString::Printf(TEXT("%s expects string"), *PropertyName);
				return false;
			}
			StrProp->SetPropertyValue(ValuePtr, StringValue);
			OutAppliedValue = StringValue;
			return true;
		}

		if (FNameProperty* NameProp = CastField<FNameProperty>(Property))
		{
			FString StringValue;
			if (!JsonValue->TryGetString(StringValue))
			{
				OutError = FString::Printf(TEXT("%s expects name/string"), *PropertyName);
				return false;
			}
			NameProp->SetPropertyValue(ValuePtr, FName(*StringValue));
			OutAppliedValue = StringValue;
			return true;
		}

		if (FSoftClassProperty* SoftClassProp = CastField<FSoftClassProperty>(Property))
		{
			FString PathValue;
			if (!JsonValue->TryGetString(PathValue))
			{
				OutError = FString::Printf(TEXT("%s expects class path string"), *PropertyName);
				return false;
			}
			if (PathValue.IsEmpty())
			{
				SoftClassProp->SetPropertyValue(ValuePtr, FSoftObjectPtr());
				OutAppliedValue = TEXT("");
				return true;
			}

			FString ClassError;
			UClass* ResolvedClass = ResolveClassOrBlueprintGeneratedClass(PathValue, ClassError);
			if (!ResolvedClass)
			{
				OutError = ClassError;
				return false;
			}
			if (SoftClassProp->MetaClass && !ResolvedClass->IsChildOf(SoftClassProp->MetaClass))
			{
				OutError = FString::Printf(
					TEXT("%s expects subclass of %s"),
					*PropertyName,
					*SoftClassProp->MetaClass->GetName());
				return false;
			}
			SoftClassProp->SetPropertyValue(ValuePtr, FSoftObjectPtr(ResolvedClass));
			OutAppliedValue = ResolvedClass->GetPathName();
			return true;
		}

		if (FSoftObjectProperty* SoftObjProp = CastField<FSoftObjectProperty>(Property))
		{
			FString PathValue;
			if (!JsonValue->TryGetString(PathValue))
			{
				OutError = FString::Printf(TEXT("%s expects asset path string"), *PropertyName);
				return false;
			}
			if (PathValue.IsEmpty())
			{
				SoftObjProp->SetPropertyValue(ValuePtr, FSoftObjectPtr());
				OutAppliedValue = TEXT("");
				return true;
			}

			const FString ObjectPath = NormalizeObjectAssetPath(PathValue);
			UObject* Loaded = SoftObjProp->PropertyClass
				? StaticLoadObject(SoftObjProp->PropertyClass, nullptr, *ObjectPath)
				: StaticLoadObject(UObject::StaticClass(), nullptr, *ObjectPath);
			if (!Loaded)
			{
				OutError = FString::Printf(TEXT("Failed to load soft object: %s"), *ObjectPath);
				return false;
			}
			SoftObjProp->SetPropertyValue(ValuePtr, FSoftObjectPtr(Loaded));
			OutAppliedValue = Loaded->GetPathName();
			return true;
		}

		if (FClassProperty* ClassProp = CastField<FClassProperty>(Property))
		{
			FString PathValue;
			if (!JsonValue->TryGetString(PathValue))
			{
				OutError = FString::Printf(TEXT("%s expects class path string"), *PropertyName);
				return false;
			}
			if (PathValue.IsEmpty())
			{
				ClassProp->SetPropertyValue(ValuePtr, nullptr);
				OutAppliedValue = TEXT("");
				return true;
			}

			FString ClassError;
			UClass* ResolvedClass = ResolveClassOrBlueprintGeneratedClass(PathValue, ClassError);
			if (!ResolvedClass)
			{
				OutError = ClassError;
				return false;
			}
			if (ClassProp->MetaClass && !ResolvedClass->IsChildOf(ClassProp->MetaClass))
			{
				OutError = FString::Printf(
					TEXT("%s expects subclass of %s"),
					*PropertyName,
					*ClassProp->MetaClass->GetName());
				return false;
			}
			ClassProp->SetPropertyValue(ValuePtr, ResolvedClass);
			OutAppliedValue = ResolvedClass->GetPathName();
			return true;
		}

		if (FObjectPropertyBase* ObjProp = CastField<FObjectPropertyBase>(Property))
		{
			FString PathValue;
			if (!JsonValue->TryGetString(PathValue))
			{
				OutError = FString::Printf(TEXT("%s expects asset path string"), *PropertyName);
				return false;
			}
			if (PathValue.IsEmpty())
			{
				ObjProp->SetObjectPropertyValue(ValuePtr, nullptr);
				OutAppliedValue = TEXT("");
				return true;
			}

			const FString ObjectPath = NormalizeObjectAssetPath(PathValue);
			UClass* ExpectedClass = ObjProp->PropertyClass ? ObjProp->PropertyClass.Get() : UObject::StaticClass();
			UObject* Loaded = StaticLoadObject(ExpectedClass, nullptr, *ObjectPath);
			if (!Loaded)
			{
				OutError = FString::Printf(TEXT("Failed to load object: %s"), *ObjectPath);
				return false;
			}
			ObjProp->SetObjectPropertyValue(ValuePtr, Loaded);
			OutAppliedValue = Loaded->GetPathName();
			return true;
		}

		OutError = FString::Printf(
			TEXT("Unsupported property type for %s: %s"),
			*PropertyName,
			*Property->GetClass()->GetName());
		return false;
	}
}

FAIToolResponse FAIBlueprintTools::SetBlueprintDefaults(const TSharedPtr<FJsonObject>& Params)
{
	const FString AssetPath = AIUEBridgeHelpers::GetJsonStringField(Params, TEXT("asset_path"));
	if (AssetPath.IsEmpty())
	{
		return AIUEBridgeHelpers::MakeError(TEXT("Missing required field: asset_path"));
	}

	const TArray<TSharedPtr<FJsonValue>>* PropertiesArray = nullptr;
	if (!Params->TryGetArrayField(TEXT("properties"), PropertiesArray) || !PropertiesArray || PropertiesArray->Num() == 0)
	{
		return AIUEBridgeHelpers::MakeError(TEXT("Missing required field: properties (non-empty array)"));
	}

	FString LoadError;
	UBlueprint* Blueprint = AIUEBridgeHelpers::LoadBlueprintAsset(AssetPath, LoadError);
	if (!Blueprint)
	{
		return AIUEBridgeHelpers::MakeError(LoadError);
	}

	FKismetEditorUtilities::CompileBlueprint(Blueprint);
	if (!Blueprint->GeneratedClass)
	{
		return AIUEBridgeHelpers::MakeError(TEXT("Blueprint has no GeneratedClass after compile"));
	}

	UObject* CDO = Blueprint->GeneratedClass->GetDefaultObject();
	if (!CDO)
	{
		return AIUEBridgeHelpers::MakeError(TEXT("Failed to get Blueprint CDO"));
	}

	Blueprint->Modify();
	CDO->Modify();

	TSharedPtr<FJsonObject> Applied = MakeShared<FJsonObject>();
	TArray<TSharedPtr<FJsonValue>> Errors;

	for (const TSharedPtr<FJsonValue>& EntryValue : *PropertiesArray)
	{
		const TSharedPtr<FJsonObject> Entry = EntryValue.IsValid() ? EntryValue->AsObject() : nullptr;
		if (!Entry.IsValid())
		{
			continue;
		}

		const FString PropName = AIUEBridgeHelpers::GetJsonStringField(Entry, TEXT("name"));
		if (PropName.IsEmpty())
		{
			continue;
		}

		const TSharedPtr<FJsonValue>* ValueField = Entry->Values.Find(TEXT("value"));
		if (!ValueField || !ValueField->IsValid())
		{
			TSharedPtr<FJsonObject> Err = MakeShared<FJsonObject>();
			Err->SetStringField(TEXT("name"), PropName);
			Err->SetStringField(TEXT("error"), TEXT("Missing value"));
			Errors.Add(MakeShared<FJsonValueObject>(Err));
			continue;
		}

		FString AppliedValue;
		FString PropError;
		if (!SetCDOPropertyFromJson(CDO, PropName, *ValueField, AppliedValue, PropError))
		{
			TSharedPtr<FJsonObject> Err = MakeShared<FJsonObject>();
			Err->SetStringField(TEXT("name"), PropName);
			Err->SetStringField(TEXT("error"), PropError);
			Errors.Add(MakeShared<FJsonValueObject>(Err));
			continue;
		}

		Applied->SetStringField(PropName, AppliedValue);
	}

	if (Applied->Values.Num() == 0)
	{
		TSharedPtr<FJsonObject> Data = MakeShared<FJsonObject>();
		Data->SetArrayField(TEXT("errors"), Errors);
		return AIUEBridgeHelpers::MakeError(
			Errors.Num() > 0
				? TEXT("Failed to set any blueprint defaults")
				: TEXT("No valid properties provided"));
	}

	FBlueprintEditorUtils::MarkBlueprintAsModified(Blueprint);
	FKismetEditorUtilities::CompileBlueprint(Blueprint);

	TArray<UPackage*> PackagesToSave;
	PackagesToSave.Add(Blueprint->GetOutermost());
	FEditorFileUtils::PromptForCheckoutAndSave(PackagesToSave, /*bCheckDirty=*/false, /*bPromptToSave=*/false);

	TSharedPtr<FJsonObject> Data = MakeShared<FJsonObject>();
	Data->SetStringField(TEXT("asset_path"), Blueprint->GetPathName());
	Data->SetObjectField(TEXT("applied"), Applied);
	Data->SetArrayField(TEXT("errors"), Errors);
	Data->SetNumberField(TEXT("applied_count"), Applied->Values.Num());
	Data->SetNumberField(TEXT("error_count"), Errors.Num());

	return AIUEBridgeHelpers::MakeSuccess(
		Data,
		Errors.Num() > 0
			? TEXT("Blueprint defaults partially applied")
			: TEXT("Blueprint defaults applied"));
}

namespace
{
	UBlueprint* ResolveBlueprintOrLevelScript(const FString& AssetPath, FString& OutError)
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
		UObject* Loaded = SoftPath.TryLoad();
		if (!Loaded)
		{
			OutError = FString::Printf(TEXT("Failed to load asset: %s"), *AssetPath);
			return nullptr;
		}

		if (UBlueprint* AsBP = Cast<UBlueprint>(Loaded))
		{
			return AsBP;
		}

		if (UWorld* World = Cast<UWorld>(Loaded))
		{
			if (World->PersistentLevel)
			{
				if (ULevelScriptBlueprint* LevelBP = Cast<ULevelScriptBlueprint>(
						World->PersistentLevel->GetLevelScriptBlueprint(/*bDontCreate*/ false)))
				{
					return LevelBP;
				}
			}
			OutError = FString::Printf(TEXT("Map has no Level Script Blueprint: %s"), *AssetPath);
			return nullptr;
		}

		OutError = FString::Printf(TEXT("Asset is not a Blueprint or Map: %s"), *AssetPath);
		return nullptr;
	}

	bool ShouldRemoveGraphNode(UEdGraphNode* Node, FString& OutReason)
	{
		if (!Node)
		{
			return false;
		}

		if (UK2Node_CallFunction* Call = Cast<UK2Node_CallFunction>(Node))
		{
			if (Call->GetTargetFunction() == nullptr)
			{
				OutReason = FString::Printf(
					TEXT("Missing function call: %s"),
					*Call->FunctionReference.GetMemberName().ToString());
				return true;
			}
		}

		// 节点自身标记为错误（如引脚已不存在）
		if (Node->bHasCompilerMessage && Node->ErrorType >= EMessageSeverity::Error)
		{
			OutReason = Node->ErrorMsg.IsEmpty()
				? FString::Printf(TEXT("Compiler error node: %s"), *Node->GetNodeTitle(ENodeTitleType::ListView).ToString())
				: Node->ErrorMsg;
			return true;
		}

		return false;
	}
}

FAIToolResponse FAIBlueprintTools::FixBrokenGraphNodes(const TSharedPtr<FJsonObject>& Params)
{
	const FString AssetPath = AIUEBridgeHelpers::GetJsonStringField(Params, TEXT("asset_path"));
	if (AssetPath.IsEmpty())
	{
		return AIUEBridgeHelpers::MakeError(TEXT("Missing required field: asset_path"));
	}

	FString LoadError;
	UBlueprint* Blueprint = ResolveBlueprintOrLevelScript(AssetPath, LoadError);
	if (!Blueprint)
	{
		return AIUEBridgeHelpers::MakeError(LoadError);
	}

	TArray<UEdGraph*> Graphs;
	Graphs.Append(Blueprint->UbergraphPages);
	Graphs.Append(Blueprint->FunctionGraphs);
	Graphs.Append(Blueprint->MacroGraphs);
	for (const FBPInterfaceDescription& Iface : Blueprint->ImplementedInterfaces)
	{
		Graphs.Append(Iface.Graphs);
	}

	TArray<TSharedPtr<FJsonValue>> Removed;
	int32 RemovedCount = 0;

	auto CollectAndRemove = [&](bool bOnlyMissingCalls)
	{
		for (UEdGraph* Graph : Graphs)
		{
			if (!Graph)
			{
				continue;
			}

			TArray<UEdGraphNode*> ToRemove;
			for (UEdGraphNode* Node : Graph->Nodes)
			{
				FString Reason;
				if (bOnlyMissingCalls)
				{
					if (UK2Node_CallFunction* Call = Cast<UK2Node_CallFunction>(Node))
					{
						if (Call->GetTargetFunction() == nullptr)
						{
							Reason = FString::Printf(
								TEXT("Missing function call: %s"),
								*Call->FunctionReference.GetMemberName().ToString());
							TSharedPtr<FJsonObject> Info = MakeShared<FJsonObject>();
							Info->SetStringField(TEXT("graph"), Graph->GetName());
							Info->SetStringField(TEXT("node"), Node->GetNodeTitle(ENodeTitleType::ListView).ToString());
							Info->SetStringField(TEXT("reason"), Reason);
							Removed.Add(MakeShared<FJsonValueObject>(Info));
							ToRemove.Add(Node);
						}
						else
						{
							// 刷新引脚，清掉「引脚已不存在」
							Call->ReconstructNode();
						}
					}
				}
				else if (ShouldRemoveGraphNode(Node, Reason))
				{
					TSharedPtr<FJsonObject> Info = MakeShared<FJsonObject>();
					Info->SetStringField(TEXT("graph"), Graph->GetName());
					Info->SetStringField(TEXT("node"), Node->GetNodeTitle(ENodeTitleType::ListView).ToString());
					Info->SetStringField(TEXT("reason"), Reason);
					Removed.Add(MakeShared<FJsonValueObject>(Info));
					ToRemove.Add(Node);
				}
			}

			for (UEdGraphNode* Node : ToRemove)
			{
				FBlueprintEditorUtils::RemoveNode(Blueprint, Node, /*bDontRecompile=*/true);
				++RemovedCount;
			}
		}
	};

	// 先删缺失函数调用，再编译标记错误节点，再清一轮
	CollectAndRemove(true);
	FBlueprintEditorUtils::MarkBlueprintAsStructurallyModified(Blueprint);
	FKismetEditorUtilities::CompileBlueprint(Blueprint);
	CollectAndRemove(false);
	FBlueprintEditorUtils::MarkBlueprintAsStructurallyModified(Blueprint);
	FKismetEditorUtilities::CompileBlueprint(Blueprint);

	TArray<UPackage*> PackagesToSave;
	PackagesToSave.Add(Blueprint->GetOutermost());
	FEditorFileUtils::PromptForCheckoutAndSave(PackagesToSave, /*bCheckDirty=*/false, /*bPromptToSave=*/false);

	TSharedPtr<FJsonObject> Data = MakeShared<FJsonObject>();
	Data->SetStringField(TEXT("asset_path"), Blueprint->GetPathName());
	Data->SetNumberField(TEXT("removed_count"), RemovedCount);
	Data->SetArrayField(TEXT("removed"), Removed);
	Data->SetStringField(
		TEXT("compile_status"),
		Blueprint->Status == BS_UpToDate ? TEXT("UpToDate") : TEXT("NeedsFix"));

	return AIUEBridgeHelpers::MakeSuccess(
		Data,
		FString::Printf(TEXT("Removed %d broken node(s)"), RemovedCount));
}

FAIToolResponse FAIBlueprintTools::CreateUserDefinedEnum(const TSharedPtr<FJsonObject>& Params)
{
	const FString Name = AIUEBridgeHelpers::GetJsonStringField(Params, TEXT("name"));
	const FString Path = AIUEBridgeHelpers::NormalizeAssetPath(
		AIUEBridgeHelpers::GetJsonStringField(Params, TEXT("path"), TEXT("/Game")));

	if (Name.IsEmpty())
	{
		return AIUEBridgeHelpers::MakeError(TEXT("Missing required field: name"));
	}

	TArray<FString> EnumNames;
	const TArray<TSharedPtr<FJsonValue>>* NamesArray = nullptr;
	if (Params.IsValid() && Params->TryGetArrayField(TEXT("enumerators"), NamesArray) && NamesArray)
	{
		for (const TSharedPtr<FJsonValue>& V : *NamesArray)
		{
			if (V.IsValid() && V->Type == EJson::String)
			{
				EnumNames.Add(V->AsString());
			}
		}
	}
	if (EnumNames.Num() == 0)
	{
		EnumNames = { TEXT("NewEnumerator0"), TEXT("NewEnumerator1"), TEXT("NewEnumerator2") };
	}

	IAssetTools& AssetTools = FModuleManager::LoadModuleChecked<FAssetToolsModule>(TEXT("AssetTools")).Get();
	UEnumFactory* Factory = NewObject<UEnumFactory>();
	UObject* NewAsset = AssetTools.CreateAsset(Name, Path, UUserDefinedEnum::StaticClass(), Factory);
	UUserDefinedEnum* EnumAsset = Cast<UUserDefinedEnum>(NewAsset);
	if (!EnumAsset)
	{
		return AIUEBridgeHelpers::MakeError(TEXT("Failed to create UserDefinedEnum"));
	}

	// 新建枚举通常已有 NewEnumerator0，按需补齐并设置显示名
	while (EnumAsset->NumEnums() - 1 < EnumNames.Num()) // -1 跳过 _MAX
	{
		FEnumEditorUtils::AddNewEnumeratorForUserDefinedEnum(EnumAsset);
	}
	for (int32 i = 0; i < EnumNames.Num(); ++i)
	{
		FEnumEditorUtils::SetEnumeratorDisplayName(
			EnumAsset,
			i,
			FText::FromString(EnumNames[i]));
	}

	TArray<UPackage*> PackagesToSave;
	PackagesToSave.Add(EnumAsset->GetOutermost());
	FEditorFileUtils::PromptForCheckoutAndSave(PackagesToSave, false, false);

	TSharedPtr<FJsonObject> Data = MakeShared<FJsonObject>();
	Data->SetStringField(TEXT("path"), EnumAsset->GetPathName());
	Data->SetNumberField(TEXT("enumerator_count"), EnumNames.Num());
	return AIUEBridgeHelpers::MakeSuccess(Data, TEXT("UserDefinedEnum created"));
}

namespace
{
	void CollectAllGraphs(UBlueprint* Blueprint, TArray<UEdGraph*>& OutGraphs)
	{
		OutGraphs.Reset();
		if (!Blueprint)
		{
			return;
		}
		OutGraphs.Append(Blueprint->UbergraphPages);
		OutGraphs.Append(Blueprint->FunctionGraphs);
		OutGraphs.Append(Blueprint->MacroGraphs);
		for (const FBPInterfaceDescription& Iface : Blueprint->ImplementedInterfaces)
		{
			OutGraphs.Append(Iface.Graphs);
		}
	}

	UEdGraph* FindGraphByName(UBlueprint* Blueprint, const FString& GraphName)
	{
		TArray<UEdGraph*> Graphs;
		CollectAllGraphs(Blueprint, Graphs);
		if (GraphName.IsEmpty() || GraphName.Equals(TEXT("EventGraph"), ESearchCase::IgnoreCase))
		{
			for (UEdGraph* G : Graphs)
			{
				if (G && G->GetFName() == UEdGraphSchema_K2::GN_EventGraph)
				{
					return G;
				}
			}
			return Blueprint->UbergraphPages.Num() > 0 ? Blueprint->UbergraphPages[0] : nullptr;
		}
		for (UEdGraph* G : Graphs)
		{
			if (G && G->GetName().Equals(GraphName, ESearchCase::IgnoreCase))
			{
				return G;
			}
		}
		return nullptr;
	}

	UEdGraphNode* FindNodeByTitle(UEdGraph* Graph, const FString& NodeTitle, int32 Index = 0)
	{
		if (!Graph)
		{
			return nullptr;
		}
		int32 Match = 0;
		for (UEdGraphNode* Node : Graph->Nodes)
		{
			if (!Node)
			{
				continue;
			}
			const FString Title = Node->GetNodeTitle(ENodeTitleType::ListView).ToString();
			if (Title.Equals(NodeTitle, ESearchCase::IgnoreCase) || Node->GetName().Equals(NodeTitle, ESearchCase::IgnoreCase))
			{
				if (Match == Index)
				{
					return Node;
				}
				++Match;
			}
		}
		return nullptr;
	}

	UEdGraphPin* FindPinByName(UEdGraphNode* Node, const FString& PinName, EEdGraphPinDirection Direction = EGPD_MAX)
	{
		if (!Node)
		{
			return nullptr;
		}
		for (UEdGraphPin* Pin : Node->Pins)
		{
			if (!Pin)
			{
				continue;
			}
			if (Direction != EGPD_MAX && Pin->Direction != Direction)
			{
				continue;
			}
			if (Pin->PinName.ToString().Equals(PinName, ESearchCase::IgnoreCase)
				|| Pin->GetDisplayName().ToString().Equals(PinName, ESearchCase::IgnoreCase))
			{
				return Pin;
			}
		}
		return nullptr;
	}

	bool GetPackageFilenameOnDisk(UObject* Asset, FString& OutFilename, FString& OutError)
	{
		if (!Asset)
		{
			OutError = TEXT("Asset is null");
			return false;
		}
		UPackage* Package = Asset->GetOutermost();
		FString PackageName = Package->GetName();
		FString Filename;
		if (!FPackageName::DoesPackageExist(PackageName, &Filename))
		{
			// try convert
			if (!FPackageName::TryConvertLongPackageNameToFilename(PackageName, Filename, FPackageName::GetAssetPackageExtension()))
			{
				if (!FPackageName::TryConvertLongPackageNameToFilename(PackageName, Filename, FPackageName::GetMapPackageExtension()))
				{
					OutError = FString::Printf(TEXT("Cannot resolve package file for %s"), *PackageName);
					return false;
				}
			}
		}
		OutFilename = Filename;
		return true;
	}

	TSharedPtr<FJsonObject> ExportGraphSummary(UBlueprint* Blueprint)
	{
		TSharedPtr<FJsonObject> Root = MakeShared<FJsonObject>();
		Root->SetStringField(TEXT("blueprint"), Blueprint->GetPathName());
		TArray<TSharedPtr<FJsonValue>> GraphArr;
		TArray<UEdGraph*> Graphs;
		CollectAllGraphs(Blueprint, Graphs);
		for (UEdGraph* Graph : Graphs)
		{
			if (!Graph)
			{
				continue;
			}
			TSharedPtr<FJsonObject> GObj = MakeShared<FJsonObject>();
			GObj->SetStringField(TEXT("name"), Graph->GetName());
			TArray<TSharedPtr<FJsonValue>> Nodes;
			for (UEdGraphNode* Node : Graph->Nodes)
			{
				if (!Node)
				{
					continue;
				}
				TSharedPtr<FJsonObject> NObj = MakeShared<FJsonObject>();
				NObj->SetStringField(TEXT("name"), Node->GetName());
				NObj->SetStringField(TEXT("title"), Node->GetNodeTitle(ENodeTitleType::ListView).ToString());
				NObj->SetStringField(TEXT("class"), Node->GetClass()->GetName());
				NObj->SetNumberField(TEXT("pos_x"), Node->NodePosX);
				NObj->SetNumberField(TEXT("pos_y"), Node->NodePosY);
				if (UK2Node_CallFunction* Call = Cast<UK2Node_CallFunction>(Node))
				{
					NObj->SetStringField(TEXT("function"), Call->FunctionReference.GetMemberName().ToString());
				}
				if (UK2Node_CustomEvent* Ev = Cast<UK2Node_CustomEvent>(Node))
				{
					NObj->SetStringField(TEXT("custom_event"), Ev->CustomFunctionName.ToString());
				}
				TArray<TSharedPtr<FJsonValue>> Pins;
				for (UEdGraphPin* Pin : Node->Pins)
				{
					if (!Pin)
					{
						continue;
					}
					TSharedPtr<FJsonObject> PObj = MakeShared<FJsonObject>();
					PObj->SetStringField(TEXT("name"), Pin->PinName.ToString());
					PObj->SetStringField(TEXT("direction"), Pin->Direction == EGPD_Input ? TEXT("input") : TEXT("output"));
					TArray<TSharedPtr<FJsonValue>> Links;
					for (UEdGraphPin* Linked : Pin->LinkedTo)
					{
						if (!Linked || !Linked->GetOwningNode())
						{
							continue;
						}
						TSharedPtr<FJsonObject> LObj = MakeShared<FJsonObject>();
						LObj->SetStringField(TEXT("node"), Linked->GetOwningNode()->GetNodeTitle(ENodeTitleType::ListView).ToString());
						LObj->SetStringField(TEXT("pin"), Linked->PinName.ToString());
						Links.Add(MakeShared<FJsonValueObject>(LObj));
					}
					PObj->SetArrayField(TEXT("links"), Links);
					Pins.Add(MakeShared<FJsonValueObject>(PObj));
				}
				NObj->SetArrayField(TEXT("pins"), Pins);
				Nodes.Add(MakeShared<FJsonValueObject>(NObj));
			}
			GObj->SetArrayField(TEXT("nodes"), Nodes);
			GraphArr.Add(MakeShared<FJsonValueObject>(GObj));
		}
		Root->SetArrayField(TEXT("graphs"), GraphArr);
		return Root;
	}
}

FAIToolResponse FAIBlueprintTools::RefreshBlueprintNodes(const TSharedPtr<FJsonObject>& Params)
{
	const FString AssetPath = AIUEBridgeHelpers::GetJsonStringField(Params, TEXT("asset_path"));
	if (AssetPath.IsEmpty())
	{
		return AIUEBridgeHelpers::MakeError(TEXT("Missing required field: asset_path"));
	}

	FString LoadError;
	UBlueprint* Blueprint = ResolveBlueprintOrLevelScript(AssetPath, LoadError);
	if (!Blueprint)
	{
		return AIUEBridgeHelpers::MakeError(LoadError);
	}

	TArray<UEdGraph*> Graphs;
	CollectAllGraphs(Blueprint, Graphs);
	int32 Refreshed = 0;
	for (UEdGraph* Graph : Graphs)
	{
		if (!Graph)
		{
			continue;
		}
		for (UEdGraphNode* Node : Graph->Nodes)
		{
			if (UK2Node* K2 = Cast<UK2Node>(Node))
			{
				K2->ReconstructNode();
				++Refreshed;
			}
		}
	}

	FBlueprintEditorUtils::MarkBlueprintAsStructurallyModified(Blueprint);
	FKismetEditorUtilities::CompileBlueprint(Blueprint);
	TArray<UPackage*> PackagesToSave;
	PackagesToSave.Add(Blueprint->GetOutermost());
	FEditorFileUtils::PromptForCheckoutAndSave(PackagesToSave, false, false);

	TSharedPtr<FJsonObject> Data = MakeShared<FJsonObject>();
	Data->SetStringField(TEXT("asset_path"), Blueprint->GetPathName());
	Data->SetNumberField(TEXT("refreshed_count"), Refreshed);
	Data->SetStringField(TEXT("compile_status"), Blueprint->Status == BS_UpToDate ? TEXT("UpToDate") : TEXT("NeedsFix"));
	return AIUEBridgeHelpers::MakeSuccess(Data, FString::Printf(TEXT("Refreshed %d node(s)"), Refreshed));
}

FAIToolResponse FAIBlueprintTools::BackupBlueprintGraph(const TSharedPtr<FJsonObject>& Params)
{
	const FString AssetPath = AIUEBridgeHelpers::GetJsonStringField(Params, TEXT("asset_path"));
	if (AssetPath.IsEmpty())
	{
		return AIUEBridgeHelpers::MakeError(TEXT("Missing required field: asset_path"));
	}

	FString LoadError;
	UBlueprint* Blueprint = ResolveBlueprintOrLevelScript(AssetPath, LoadError);
	if (!Blueprint)
	{
		return AIUEBridgeHelpers::MakeError(LoadError);
	}

	// 先保存当前包，保证磁盘与内存一致
	TArray<UPackage*> PackagesToSave;
	PackagesToSave.Add(Blueprint->GetOutermost());
	FEditorFileUtils::PromptForCheckoutAndSave(PackagesToSave, false, false);

	FString SourceFile;
	FString FileError;
	if (!GetPackageFilenameOnDisk(Blueprint, SourceFile, FileError))
	{
		return AIUEBridgeHelpers::MakeError(FileError);
	}

	const FString Stamp = FDateTime::Now().ToString(TEXT("%Y%m%d_%H%M%S"));
	const FString SafeName = Blueprint->GetOutermost()->GetName().Replace(TEXT("/"), TEXT("_"));
	const FString BackupRoot = FPaths::ProjectSavedDir() / TEXT("AIUEBridge") / TEXT("blueprint_backups") / Stamp / SafeName;
	IFileManager::Get().MakeDirectory(*BackupRoot, true);

	const FString DestFile = BackupRoot / FPaths::GetCleanFilename(SourceFile);
	if (!IFileManager::Get().Copy(*DestFile, *SourceFile))
	{
		return AIUEBridgeHelpers::MakeError(FString::Printf(TEXT("Failed to copy package to %s"), *DestFile));
	}

	TSharedPtr<FJsonObject> Summary = ExportGraphSummary(Blueprint);
	Summary->SetStringField(TEXT("source_file"), SourceFile);
	Summary->SetStringField(TEXT("backup_file"), DestFile);
	Summary->SetStringField(TEXT("package"), Blueprint->GetOutermost()->GetName());

	FString JsonText;
	const TSharedRef<TJsonWriter<>> Writer = TJsonWriterFactory<>::Create(&JsonText);
	FJsonSerializer::Serialize(Summary.ToSharedRef(), Writer);
	const FString JsonPath = BackupRoot / TEXT("graph_summary.json");
	FFileHelper::SaveStringToFile(JsonText, *JsonPath);

	TSharedPtr<FJsonObject> Data = MakeShared<FJsonObject>();
	Data->SetStringField(TEXT("backup_dir"), BackupRoot);
	Data->SetStringField(TEXT("backup_file"), DestFile);
	Data->SetStringField(TEXT("graph_summary"), JsonPath);
	Data->SetStringField(TEXT("package"), Blueprint->GetOutermost()->GetName());
	return AIUEBridgeHelpers::MakeSuccess(Data, TEXT("Blueprint backup created"));
}

FAIToolResponse FAIBlueprintTools::RestoreBlueprintGraph(const TSharedPtr<FJsonObject>& Params)
{
	const bool bConfirm = AIUEBridgeHelpers::GetJsonBoolField(Params, TEXT("confirm"), false);
	if (!bConfirm)
	{
		FAIToolResponse Refused;
		Refused.bSuccess = false;
		Refused.ErrorCode = TEXT("OVERWRITE_NOT_CONFIRMED");
		Refused.Message = TEXT("restore_blueprint_graph overwrites the package file; pass confirm=true");
		return Refused;
	}

	const FString BackupDir = AIUEBridgeHelpers::GetJsonStringField(Params, TEXT("backup_dir"));
	const FString AssetPath = AIUEBridgeHelpers::GetJsonStringField(Params, TEXT("asset_path"));
	if (BackupDir.IsEmpty())
	{
		return AIUEBridgeHelpers::MakeError(TEXT("Missing required field: backup_dir"));
	}
	if (!FPaths::DirectoryExists(BackupDir))
	{
		return AIUEBridgeHelpers::MakeError(FString::Printf(TEXT("Backup dir not found: %s"), *BackupDir));
	}

	// 优先读 graph_summary.json 里的路径
	FString PackageName;
	FString BackupFile;
	FString TargetFile;
	const FString SummaryPath = BackupDir / TEXT("graph_summary.json");
	if (FPaths::FileExists(SummaryPath))
	{
		FString JsonText;
		if (FFileHelper::LoadFileToString(JsonText, *SummaryPath))
		{
			TSharedPtr<FJsonObject> Summary = AIUEBridgeHelpers::ParseJsonObject(JsonText);
			if (Summary.IsValid())
			{
				PackageName = Summary->GetStringField(TEXT("package"));
				BackupFile = Summary->GetStringField(TEXT("backup_file"));
				TargetFile = Summary->GetStringField(TEXT("source_file"));
			}
		}
	}

	if (BackupFile.IsEmpty() || !FPaths::FileExists(BackupFile))
	{
		TArray<FString> Files;
		IFileManager::Get().FindFiles(Files, *(BackupDir / TEXT("*.*")), true, false);
		for (const FString& F : Files)
		{
			if (F.EndsWith(TEXT(".uasset")) || F.EndsWith(TEXT(".umap")))
			{
				BackupFile = BackupDir / F;
				break;
			}
		}
	}
	if (BackupFile.IsEmpty() || !FPaths::FileExists(BackupFile))
	{
		return AIUEBridgeHelpers::MakeError(TEXT("No .uasset/.umap found in backup_dir"));
	}

	if (TargetFile.IsEmpty() && !AssetPath.IsEmpty())
	{
		FString LoadError;
		UBlueprint* BP = ResolveBlueprintOrLevelScript(AssetPath, LoadError);
		if (BP)
		{
			FString Err;
			GetPackageFilenameOnDisk(BP, TargetFile, Err);
			PackageName = BP->GetOutermost()->GetName();
		}
	}
	if (TargetFile.IsEmpty())
	{
		return AIUEBridgeHelpers::MakeError(TEXT("Cannot resolve restore target file; pass asset_path or use a backup with graph_summary.json"));
	}

	if (!PackageName.IsEmpty())
	{
		if (UPackage* Existing = FindPackage(nullptr, *PackageName))
		{
			ResetLoaders(Existing);
		}
	}

	if (!IFileManager::Get().Copy(*TargetFile, *BackupFile, true, true))
	{
		return AIUEBridgeHelpers::MakeError(FString::Printf(TEXT("Failed to restore file to %s"), *TargetFile));
	}

	if (!PackageName.IsEmpty())
	{
		LoadPackage(nullptr, *PackageName, LOAD_None);
	}

	TSharedPtr<FJsonObject> Data = MakeShared<FJsonObject>();
	Data->SetStringField(TEXT("backup_dir"), BackupDir);
	Data->SetStringField(TEXT("restored_file"), TargetFile);
	Data->SetStringField(TEXT("package"), PackageName);
	return AIUEBridgeHelpers::MakeSuccess(Data, TEXT("Blueprint restored from backup (reopen asset if already open)"));
}

FAIToolResponse FAIBlueprintTools::AddGraphNode(const TSharedPtr<FJsonObject>& Params)
{
	const FString AssetPath = AIUEBridgeHelpers::GetJsonStringField(Params, TEXT("asset_path"));
	const FString NodeType = AIUEBridgeHelpers::GetJsonStringField(Params, TEXT("node_type"));
	const FString GraphName = AIUEBridgeHelpers::GetJsonStringField(Params, TEXT("graph"), TEXT("EventGraph"));
	const int32 PosX = static_cast<int32>(AIUEBridgeHelpers::GetJsonNumberField(Params, TEXT("pos_x"), 0));
	const int32 PosY = static_cast<int32>(AIUEBridgeHelpers::GetJsonNumberField(Params, TEXT("pos_y"), 0));

	if (AssetPath.IsEmpty() || NodeType.IsEmpty())
	{
		return AIUEBridgeHelpers::MakeError(TEXT("Missing required fields: asset_path, node_type"));
	}

	FString LoadError;
	UBlueprint* Blueprint = ResolveBlueprintOrLevelScript(AssetPath, LoadError);
	if (!Blueprint)
	{
		return AIUEBridgeHelpers::MakeError(LoadError);
	}

	UEdGraph* Graph = FindGraphByName(Blueprint, GraphName);
	if (!Graph)
	{
		return AIUEBridgeHelpers::MakeError(FString::Printf(TEXT("Graph not found: %s"), *GraphName));
	}

	UEdGraphNode* NewNode = nullptr;
	const FString TypeLower = NodeType.ToLower();

	if (TypeLower == TEXT("custom_event") || TypeLower == TEXT("event"))
	{
		const FString EventName = AIUEBridgeHelpers::GetJsonStringField(Params, TEXT("event_name"));
		if (EventName.IsEmpty())
		{
			return AIUEBridgeHelpers::MakeError(TEXT("custom_event requires event_name"));
		}
		UK2Node_CustomEvent* Ev = NewObject<UK2Node_CustomEvent>(Graph);
		Ev->CustomFunctionName = FName(*EventName);
		Ev->NodePosX = PosX;
		Ev->NodePosY = PosY;
		Graph->AddNode(Ev, false, false);
		Ev->AllocateDefaultPins();
		NewNode = Ev;
	}
	else if (TypeLower == TEXT("call_function") || TypeLower == TEXT("function"))
	{
		const FString FunctionName = AIUEBridgeHelpers::GetJsonStringField(Params, TEXT("function_name"));
		const FString MemberParent = AIUEBridgeHelpers::GetJsonStringField(Params, TEXT("member_parent"));
		if (FunctionName.IsEmpty())
		{
			return AIUEBridgeHelpers::MakeError(TEXT("call_function requires function_name"));
		}

		UClass* OwnerClass = Blueprint->GeneratedClass ? Blueprint->GeneratedClass : Blueprint->SkeletonGeneratedClass;
		if (!MemberParent.IsEmpty())
		{
			if (UClass* Found = AIUEBridgeHelpers::FindClassByName(MemberParent))
			{
				OwnerClass = Found;
			}
			else
			{
				FString BPErr;
				if (UBlueprint* Other = AIUEBridgeHelpers::LoadBlueprintAsset(MemberParent, BPErr))
				{
					OwnerClass = Other->GeneratedClass ? Other->GeneratedClass : Other->SkeletonGeneratedClass;
				}
			}
		}
		if (!OwnerClass)
		{
			return AIUEBridgeHelpers::MakeError(TEXT("Cannot resolve owner class for call_function"));
		}

		UFunction* Func = OwnerClass->FindFunctionByName(*FunctionName);
		if (!Func)
		{
			// 搜索父类
			for (UClass* C = OwnerClass; C; C = C->GetSuperClass())
			{
				Func = C->FindFunctionByName(*FunctionName);
				if (Func)
				{
					break;
				}
			}
		}
		if (!Func)
		{
			return AIUEBridgeHelpers::MakeError(FString::Printf(TEXT("Function not found: %s on %s"), *FunctionName, *OwnerClass->GetName()));
		}

		UK2Node_CallFunction* Call = NewObject<UK2Node_CallFunction>(Graph);
		Call->SetFromFunction(Func);
		Call->NodePosX = PosX;
		Call->NodePosY = PosY;
		Graph->AddNode(Call, false, false);
		Call->AllocateDefaultPins();
		NewNode = Call;
	}
	else if (TypeLower == TEXT("variable_get") || TypeLower == TEXT("get"))
	{
		const FString VarName = AIUEBridgeHelpers::GetJsonStringField(Params, TEXT("variable_name"));
		if (VarName.IsEmpty())
		{
			return AIUEBridgeHelpers::MakeError(TEXT("variable_get requires variable_name"));
		}
		UK2Node_VariableGet* GetNode = NewObject<UK2Node_VariableGet>(Graph);
		GetNode->VariableReference.SetSelfMember(*VarName);
		GetNode->NodePosX = PosX;
		GetNode->NodePosY = PosY;
		Graph->AddNode(GetNode, false, false);
		GetNode->AllocateDefaultPins();
		NewNode = GetNode;
	}
	else if (TypeLower == TEXT("variable_set") || TypeLower == TEXT("set"))
	{
		const FString VarName = AIUEBridgeHelpers::GetJsonStringField(Params, TEXT("variable_name"));
		if (VarName.IsEmpty())
		{
			return AIUEBridgeHelpers::MakeError(TEXT("variable_set requires variable_name"));
		}
		UK2Node_VariableSet* SetNode = NewObject<UK2Node_VariableSet>(Graph);
		SetNode->VariableReference.SetSelfMember(*VarName);
		SetNode->NodePosX = PosX;
		SetNode->NodePosY = PosY;
		Graph->AddNode(SetNode, false, false);
		SetNode->AllocateDefaultPins();
		NewNode = SetNode;
	}
	else
	{
		return AIUEBridgeHelpers::MakeError(TEXT("Unsupported node_type. Use: custom_event, call_function, variable_get, variable_set"));
	}

	FBlueprintEditorUtils::MarkBlueprintAsStructurallyModified(Blueprint);
	FKismetEditorUtilities::CompileBlueprint(Blueprint);
	TArray<UPackage*> PackagesToSave;
	PackagesToSave.Add(Blueprint->GetOutermost());
	FEditorFileUtils::PromptForCheckoutAndSave(PackagesToSave, false, false);

	TSharedPtr<FJsonObject> Data = MakeShared<FJsonObject>();
	Data->SetStringField(TEXT("asset_path"), Blueprint->GetPathName());
	Data->SetStringField(TEXT("graph"), Graph->GetName());
	Data->SetStringField(TEXT("node_type"), NodeType);
	Data->SetStringField(TEXT("node_title"), NewNode ? NewNode->GetNodeTitle(ENodeTitleType::ListView).ToString() : TEXT(""));
	Data->SetStringField(TEXT("node_name"), NewNode ? NewNode->GetName() : TEXT(""));
	return AIUEBridgeHelpers::MakeSuccess(Data, TEXT("Graph node added"));
}

FAIToolResponse FAIBlueprintTools::ConnectPins(const TSharedPtr<FJsonObject>& Params)
{
	const FString AssetPath = AIUEBridgeHelpers::GetJsonStringField(Params, TEXT("asset_path"));
	const FString GraphName = AIUEBridgeHelpers::GetJsonStringField(Params, TEXT("graph"), TEXT("EventGraph"));
	const FString FromNodeTitle = AIUEBridgeHelpers::GetJsonStringField(Params, TEXT("from_node"));
	const FString FromPinName = AIUEBridgeHelpers::GetJsonStringField(Params, TEXT("from_pin"));
	const FString ToNodeTitle = AIUEBridgeHelpers::GetJsonStringField(Params, TEXT("to_node"));
	const FString ToPinName = AIUEBridgeHelpers::GetJsonStringField(Params, TEXT("to_pin"));
	const int32 FromIndex = static_cast<int32>(AIUEBridgeHelpers::GetJsonNumberField(Params, TEXT("from_node_index"), 0));
	const int32 ToIndex = static_cast<int32>(AIUEBridgeHelpers::GetJsonNumberField(Params, TEXT("to_node_index"), 0));

	if (AssetPath.IsEmpty() || FromNodeTitle.IsEmpty() || FromPinName.IsEmpty() || ToNodeTitle.IsEmpty() || ToPinName.IsEmpty())
	{
		return AIUEBridgeHelpers::MakeError(TEXT("Missing required fields: asset_path, from_node, from_pin, to_node, to_pin"));
	}

	FString LoadError;
	UBlueprint* Blueprint = ResolveBlueprintOrLevelScript(AssetPath, LoadError);
	if (!Blueprint)
	{
		return AIUEBridgeHelpers::MakeError(LoadError);
	}

	UEdGraph* Graph = FindGraphByName(Blueprint, GraphName);
	if (!Graph)
	{
		return AIUEBridgeHelpers::MakeError(FString::Printf(TEXT("Graph not found: %s"), *GraphName));
	}

	UEdGraphNode* FromNode = FindNodeByTitle(Graph, FromNodeTitle, FromIndex);
	UEdGraphNode* ToNode = FindNodeByTitle(Graph, ToNodeTitle, ToIndex);
	if (!FromNode || !ToNode)
	{
		return AIUEBridgeHelpers::MakeError(TEXT("from_node or to_node not found (check title / index)"));
	}

	UEdGraphPin* FromPin = FindPinByName(FromNode, FromPinName, EGPD_Output);
	if (!FromPin)
	{
		FromPin = FindPinByName(FromNode, FromPinName);
	}
	UEdGraphPin* ToPin = FindPinByName(ToNode, ToPinName, EGPD_Input);
	if (!ToPin)
	{
		ToPin = FindPinByName(ToNode, ToPinName);
	}
	if (!FromPin || !ToPin)
	{
		return AIUEBridgeHelpers::MakeError(TEXT("from_pin or to_pin not found"));
	}

	const UEdGraphSchema* Schema = Graph->GetSchema();
	if (!Schema)
	{
		return AIUEBridgeHelpers::MakeError(TEXT("Graph has no schema"));
	}

	const FPinConnectionResponse Response = Schema->CanCreateConnection(FromPin, ToPin);
	if (Response.Response == CONNECT_RESPONSE_DISALLOW)
	{
		return AIUEBridgeHelpers::MakeError(FString::Printf(TEXT("Cannot connect: %s"), *Response.Message.ToString()));
	}

	Schema->TryCreateConnection(FromPin, ToPin);

	FBlueprintEditorUtils::MarkBlueprintAsModified(Blueprint);
	FKismetEditorUtilities::CompileBlueprint(Blueprint);
	TArray<UPackage*> PackagesToSave;
	PackagesToSave.Add(Blueprint->GetOutermost());
	FEditorFileUtils::PromptForCheckoutAndSave(PackagesToSave, false, false);

	TSharedPtr<FJsonObject> Data = MakeShared<FJsonObject>();
	Data->SetStringField(TEXT("asset_path"), Blueprint->GetPathName());
	Data->SetStringField(TEXT("from"), FString::Printf(TEXT("%s.%s"), *FromNodeTitle, *FromPinName));
	Data->SetStringField(TEXT("to"), FString::Printf(TEXT("%s.%s"), *ToNodeTitle, *ToPinName));
	Data->SetStringField(TEXT("compile_status"), Blueprint->Status == BS_UpToDate ? TEXT("UpToDate") : TEXT("NeedsFix"));
	return AIUEBridgeHelpers::MakeSuccess(Data, TEXT("Pins connected"));
}
