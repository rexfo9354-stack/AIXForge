#include "AIBlueprintSchemaTools.h"

#include "AIUEBridgeHelpers.h"
#include "AssetRegistry/AssetRegistryModule.h"
#include "AssetToolsModule.h"
#include "EdGraph/EdGraph.h"
#include "EdGraphSchema_K2.h"
#include "Engine/Blueprint.h"
#include "Engine/BlueprintGeneratedClass.h"
#include "Engine/DataTable.h"
#include "Engine/SimpleConstructionScript.h"
#include "Engine/SCS_Node.h"
#include "Engine/UserDefinedEnum.h"
#include "Engine/UserDefinedStruct.h"
#include "Factories/BlueprintFactory.h"
#include "HAL/FileManager.h"
#include "IAssetTools.h"
#include "InputAction.h"
#include "InputMappingContext.h"
#include "Kismet2/BlueprintEditorUtils.h"
#include "Kismet2/KismetEditorUtilities.h"
#include "Misc/FileHelper.h"
#include "Misc/Paths.h"
#include "UObject/UnrealType.h"
#include "WidgetBlueprint.h"

namespace AIBlueprintSchemaInternal
{
	static FString PinTypeToString(const FEdGraphPinType& PinType)
	{
		if (PinType.PinCategory == UEdGraphSchema_K2::PC_Boolean) return TEXT("bool");
		if (PinType.PinCategory == UEdGraphSchema_K2::PC_Byte) return TEXT("byte");
		if (PinType.PinCategory == UEdGraphSchema_K2::PC_Int) return TEXT("int32");
		if (PinType.PinCategory == UEdGraphSchema_K2::PC_Int64) return TEXT("int64");
		if (PinType.PinCategory == UEdGraphSchema_K2::PC_Real) return TEXT("float");
		if (PinType.PinCategory == UEdGraphSchema_K2::PC_String) return TEXT("FString");
		if (PinType.PinCategory == UEdGraphSchema_K2::PC_Name) return TEXT("FName");
		if (PinType.PinCategory == UEdGraphSchema_K2::PC_Text) return TEXT("FText");
		if (PinType.PinCategory == UEdGraphSchema_K2::PC_Object && PinType.PinSubCategoryObject.IsValid())
		{
			return PinType.PinSubCategoryObject->GetName() + TEXT("*");
		}
		if (PinType.PinCategory == UEdGraphSchema_K2::PC_Struct && PinType.PinSubCategoryObject.IsValid())
		{
			return PinType.PinSubCategoryObject->GetName();
		}
		return PinType.PinCategory.ToString();
	}

	static FString GetBlueprintKind(UBlueprint* Blueprint)
	{
		if (!Blueprint)
		{
			return TEXT("Unknown");
		}
		switch (Blueprint->BlueprintType)
		{
		case BPTYPE_Interface: return TEXT("BlueprintInterface");
		case BPTYPE_MacroLibrary: return TEXT("MacroLibrary");
		case BPTYPE_FunctionLibrary: return TEXT("FunctionLibrary");
		case BPTYPE_Const: return TEXT("ConstBlueprint");
		default: break;
		}
		if (Cast<UWidgetBlueprint>(Blueprint))
		{
			return TEXT("WidgetBlueprint");
		}
		return TEXT("Blueprint");
	}

	static FString GetNativeParentClassName(UBlueprint* Blueprint)
	{
		if (!Blueprint || !Blueprint->ParentClass)
		{
			return TEXT("");
		}
		return Blueprint->ParentClass->GetName();
	}

	static TSharedPtr<FJsonObject> SerializeVariable(const FBPVariableDescription& Variable)
	{
		TSharedPtr<FJsonObject> VarObj = MakeShared<FJsonObject>();
		VarObj->SetStringField(TEXT("name"), Variable.VarName.ToString());
		const FString CppType = PinTypeToString(Variable.VarType);
		VarObj->SetStringField(TEXT("type"), CppType);
		VarObj->SetStringField(TEXT("category"), Variable.Category.ToString());
		VarObj->SetStringField(TEXT("cpp_type"), CppType);
		VarObj->SetStringField(
			TEXT("cpp_uproperty"),
			FString::Printf(TEXT("UPROPERTY(EditAnywhere, BlueprintReadWrite, Category=\"%s\")"), *Variable.Category.ToString()));
		return VarObj;
	}

	static TSharedPtr<FJsonObject> SerializeComponent(USCS_Node* Node)
	{
		TSharedPtr<FJsonObject> CompObj = MakeShared<FJsonObject>();
		CompObj->SetStringField(TEXT("name"), Node->GetVariableName().ToString());
		CompObj->SetStringField(TEXT("class"), Node->ComponentTemplate->GetClass()->GetName());
		CompObj->SetStringField(
			TEXT("cpp_type"),
			Node->ComponentTemplate->GetClass()->GetName() + TEXT("*"));
		CompObj->SetStringField(
			TEXT("cpp_uproperty"),
			FString::Printf(TEXT("UPROPERTY(VisibleAnywhere, BlueprintReadOnly) %s* %s;"),
				*Node->ComponentTemplate->GetClass()->GetName(),
				*Node->GetVariableName().ToString()));
		return CompObj;
	}

	static TArray<TSharedPtr<FJsonValue>> SerializeImplementedInterfaces(UBlueprint* Blueprint)
	{
		TArray<TSharedPtr<FJsonValue>> Interfaces;
		for (const FBPInterfaceDescription& InterfaceDesc : Blueprint->ImplementedInterfaces)
		{
			TSharedPtr<FJsonObject> IfObj = MakeShared<FJsonObject>();
			IfObj->SetStringField(TEXT("name"), InterfaceDesc.Interface ? InterfaceDesc.Interface->GetName() : TEXT(""));
			IfObj->SetStringField(TEXT("path"), InterfaceDesc.Interface ? InterfaceDesc.Interface->GetPathName() : TEXT(""));
			Interfaces.Add(MakeShared<FJsonValueObject>(IfObj));
		}
		return Interfaces;
	}

	static TSharedPtr<FJsonObject> BuildBlueprintSummary(UBlueprint* Blueprint, const FString& AssetPath)
	{
		TSharedPtr<FJsonObject> Summary = MakeShared<FJsonObject>();
		Summary->SetStringField(TEXT("name"), Blueprint->GetName());
		Summary->SetStringField(TEXT("path"), AssetPath);
		Summary->SetStringField(TEXT("kind"), GetBlueprintKind(Blueprint));
		Summary->SetStringField(TEXT("parent_class"), GetNativeParentClassName(Blueprint));
		Summary->SetStringField(TEXT("generated_class"), Blueprint->GeneratedClass ? Blueprint->GeneratedClass->GetName() : TEXT(""));

		TArray<TSharedPtr<FJsonValue>> Variables;
		for (const FBPVariableDescription& Variable : Blueprint->NewVariables)
		{
			Variables.Add(MakeShared<FJsonValueObject>(SerializeVariable(Variable)));
		}
		Summary->SetArrayField(TEXT("variables"), Variables);

		TArray<TSharedPtr<FJsonValue>> Functions;
		for (UEdGraph* FunctionGraph : Blueprint->FunctionGraphs)
		{
			if (!FunctionGraph) continue;
			TSharedPtr<FJsonObject> FuncObj = MakeShared<FJsonObject>();
			FuncObj->SetStringField(TEXT("name"), FunctionGraph->GetName());
			FuncObj->SetStringField(
				TEXT("cpp_ufunction"),
				FString::Printf(TEXT("UFUNCTION(BlueprintCallable, Category=\"Default\") void %s();"), *FunctionGraph->GetName()));
			Functions.Add(MakeShared<FJsonValueObject>(FuncObj));
		}
		Summary->SetArrayField(TEXT("functions"), Functions);

		if (Blueprint->SimpleConstructionScript)
		{
			TArray<TSharedPtr<FJsonValue>> Components;
			for (USCS_Node* Node : Blueprint->SimpleConstructionScript->GetAllNodes())
			{
				if (Node && Node->ComponentTemplate)
				{
					Components.Add(MakeShared<FJsonValueObject>(SerializeComponent(Node)));
				}
			}
			Summary->SetArrayField(TEXT("components"), Components);
		}

		Summary->SetArrayField(TEXT("implemented_interfaces"), SerializeImplementedInterfaces(Blueprint));

		const FString ClassName = Blueprint->GetName();
		const FString ParentName = GetNativeParentClassName(Blueprint);
		Summary->SetStringField(
			TEXT("cpp_class_skeleton"),
			FString::Printf(
				TEXT("UCLASS(BlueprintType)\nclass A%s : public A%s\n{\n    GENERATED_BODY()\n};"),
				*ClassName,
				ParentName.IsEmpty() ? TEXT("Actor") : *ParentName));
		return Summary;
	}

	static TSharedPtr<FJsonObject> BuildInterfaceSummary(UBlueprint* InterfaceBP, const FString& AssetPath)
	{
		TSharedPtr<FJsonObject> Summary = MakeShared<FJsonObject>();
		Summary->SetStringField(TEXT("name"), InterfaceBP->GetName());
		Summary->SetStringField(TEXT("path"), AssetPath);
		Summary->SetStringField(TEXT("kind"), TEXT("BlueprintInterface"));

		TArray<TSharedPtr<FJsonValue>> Functions;
		FString CppInterfaceBody;
		for (UEdGraph* FunctionGraph : InterfaceBP->FunctionGraphs)
		{
			if (!FunctionGraph) continue;
			TSharedPtr<FJsonObject> FuncObj = MakeShared<FJsonObject>();
			FuncObj->SetStringField(TEXT("name"), FunctionGraph->GetName());
			FuncObj->SetStringField(
				TEXT("cpp_signature"),
				FString::Printf(TEXT("UFUNCTION(BlueprintCallable, BlueprintNativeEvent) void %s();"), *FunctionGraph->GetName()));
			Functions.Add(MakeShared<FJsonValueObject>(FuncObj));
			CppInterfaceBody += FString::Printf(
				TEXT("    UFUNCTION(BlueprintCallable, BlueprintNativeEvent, Category=\"Default\")\n    void %s();\n"),
				*FunctionGraph->GetName());
		}
		Summary->SetArrayField(TEXT("functions"), Functions);

		const FString IfaceName = InterfaceBP->GetName();
		const FString UInterfaceName = FString::Printf(TEXT("U%s"), *IfaceName);
		const FString IInterfaceName = FString::Printf(TEXT("I%s"), *IfaceName);
		Summary->SetStringField(
			TEXT("cpp_interface_skeleton"),
			FString::Printf(
				TEXT("UINTERFACE(MinimalAPI, BlueprintType)\nclass %s : public UInterface { GENERATED_BODY() };\n\nclass %s\n{\n    GENERATED_BODY()\npublic:\n%s};"),
				*UInterfaceName,
				*IInterfaceName,
				*CppInterfaceBody));
		return Summary;
	}

	static FString BuildCursorMarkdown(const TSharedPtr<FJsonObject>& SchemaRoot)
	{
		FString Md;
		Md += TEXT("# UE Blueprint Schema for Cursor C++ Code Generation\n\n");
		Md += TEXT("> Auto-generated by AIUEBridge. Use this context when writing C++ that mirrors or replaces Blueprint logic.\n\n");

		const TArray<TSharedPtr<FJsonValue>>* BlueprintsPtr = nullptr;
		if (SchemaRoot->TryGetArrayField(TEXT("blueprints"), BlueprintsPtr) && BlueprintsPtr)
		{
			Md += TEXT("## Blueprints\n\n");
			for (const TSharedPtr<FJsonValue>& Val : *BlueprintsPtr)
			{
				const TSharedPtr<FJsonObject> BP = Val->AsObject();
				if (!BP.IsValid()) continue;

				Md += FString::Printf(TEXT("### %s\n\n"), *BP->GetStringField(TEXT("name")));
				Md += FString::Printf(TEXT("- **Path**: `%s`\n"), *BP->GetStringField(TEXT("path")));
				Md += FString::Printf(TEXT("- **Parent**: `%s`\n"), *BP->GetStringField(TEXT("parent_class")));
				Md += FString::Printf(TEXT("- **Generated Class**: `%s`\n\n"), *BP->GetStringField(TEXT("generated_class")));

				Md += TEXT("**Suggested C++ class skeleton:**\n```cpp\n");
				Md += BP->GetStringField(TEXT("cpp_class_skeleton"));
				Md += TEXT("\n```\n\n");

				const TArray<TSharedPtr<FJsonValue>>* VarsPtr = nullptr;
				if (BP->TryGetArrayField(TEXT("variables"), VarsPtr) && VarsPtr && VarsPtr->Num() > 0)
				{
					Md += TEXT("| Variable | C++ Type | UPROPERTY hint |\n|---|---|---|\n");
					for (const TSharedPtr<FJsonValue>& V : *VarsPtr)
					{
						const TSharedPtr<FJsonObject> Var = V->AsObject();
						Md += FString::Printf(TEXT("| %s | %s | `%s` |\n"),
							*Var->GetStringField(TEXT("name")),
							*Var->GetStringField(TEXT("cpp_type")),
							*Var->GetStringField(TEXT("cpp_uproperty")));
					}
					Md += TEXT("\n");
				}

				const TArray<TSharedPtr<FJsonValue>>* IfacesPtr = nullptr;
				if (BP->TryGetArrayField(TEXT("implemented_interfaces"), IfacesPtr) && IfacesPtr && IfacesPtr->Num() > 0)
				{
					Md += TEXT("**Implemented Interfaces:** ");
					for (const TSharedPtr<FJsonValue>& I : *IfacesPtr)
					{
						Md += FString::Printf(TEXT("`%s` "), *I->AsObject()->GetStringField(TEXT("name")));
					}
					Md += TEXT("\n\n");
				}
			}
		}

		const TArray<TSharedPtr<FJsonValue>>* InterfacesPtr = nullptr;
		if (SchemaRoot->TryGetArrayField(TEXT("interfaces"), InterfacesPtr) && InterfacesPtr)
		{
			Md += TEXT("## Blueprint Interfaces\n\n");
			for (const TSharedPtr<FJsonValue>& Val : *InterfacesPtr)
			{
				const TSharedPtr<FJsonObject> If = Val->AsObject();
				if (!If.IsValid()) continue;

				Md += FString::Printf(TEXT("### %s\n\n"), *If->GetStringField(TEXT("name")));
				Md += FString::Printf(TEXT("- **Path**: `%s`\n\n"), *If->GetStringField(TEXT("path")));
				Md += TEXT("**Suggested C++ interface:**\n```cpp\n");
				Md += If->GetStringField(TEXT("cpp_interface_skeleton"));
				Md += TEXT("\n```\n\n");
			}
		}

		const TArray<TSharedPtr<FJsonValue>>* InputMapsPtr = nullptr;
		if (SchemaRoot->TryGetArrayField(TEXT("input_mappings"), InputMapsPtr) && InputMapsPtr && InputMapsPtr->Num() > 0)
		{
			Md += TEXT("## Input Mapping Contexts\n\n");
			for (const TSharedPtr<FJsonValue>& Val : *InputMapsPtr)
			{
				const TSharedPtr<FJsonObject> Ctx = Val->AsObject();
				Md += FString::Printf(TEXT("- `%s` — %d mappings\n"),
					*Ctx->GetStringField(TEXT("name")),
					static_cast<int32>(Ctx->GetNumberField(TEXT("mapping_count"))));
			}
			Md += TEXT("\n");
		}

		Md += TEXT("## Cursor Instructions\n\n");
		Md += TEXT("1. Read this schema before generating C++.\n");
		Md += TEXT("2. Match Blueprint variable/function names unless refactoring.\n");
		Md += TEXT("3. Use `UCLASS`/`UINTERFACE`/`UFUNCTION`/`UPROPERTY` macros as hinted.\n");
		Md += TEXT("4. Place new C++ under project `Source/` and rebuild.\n");
		Md += TEXT("5. After C++ compile, optionally reparent Blueprint or replace BP with native class.\n");

		return Md;
	}

	static bool ClassPathMatches(const FAssetData& AssetData, const TCHAR* Substring)
	{
		return AssetData.AssetClassPath.ToString().Contains(Substring);
	}
}

FAIToolResponse FAIBlueprintSchemaTools::ScanBlueprintAssets(const TSharedPtr<FJsonObject>& Params)
{
	using namespace AIBlueprintSchemaInternal;

	const FString Path = AIUEBridgeHelpers::NormalizeAssetPath(
		AIUEBridgeHelpers::GetJsonStringField(Params, TEXT("path"), TEXT("/Game")));
	const bool bRecursive = AIUEBridgeHelpers::GetJsonBoolField(Params, TEXT("recursive"), true);
	const bool bIncludeDetails = AIUEBridgeHelpers::GetJsonBoolField(Params, TEXT("include_details"), false);

	const FAssetRegistryModule& AssetRegistryModule = FModuleManager::LoadModuleChecked<FAssetRegistryModule>(TEXT("AssetRegistry"));
	IAssetRegistry& AssetRegistry = AssetRegistryModule.Get();

	TArray<FAssetData> AssetList;
	AssetRegistry.GetAssetsByPath(FName(*Path), AssetList, bRecursive);

	TArray<TSharedPtr<FJsonValue>> Blueprints;
	TArray<TSharedPtr<FJsonValue>> Interfaces;
	TArray<TSharedPtr<FJsonValue>> WidgetBlueprints;
	TArray<TSharedPtr<FJsonValue>> Enums;
	TArray<TSharedPtr<FJsonValue>> Structs;
	TArray<TSharedPtr<FJsonValue>> InputActions;
	TArray<TSharedPtr<FJsonValue>> InputMappings;
	TArray<TSharedPtr<FJsonValue>> DataTables;

	for (const FAssetData& AssetData : AssetList)
	{
		TSharedPtr<FJsonObject> Entry = MakeShared<FJsonObject>();
		Entry->SetStringField(TEXT("name"), AssetData.AssetName.ToString());
		Entry->SetStringField(TEXT("path"), AssetData.GetSoftObjectPath().ToString());
		Entry->SetStringField(TEXT("class"), AssetData.AssetClassPath.ToString());

		if (ClassPathMatches(AssetData, TEXT("WidgetBlueprint")))
		{
			WidgetBlueprints.Add(MakeShared<FJsonValueObject>(Entry));
			continue;
		}
		if (ClassPathMatches(AssetData, TEXT("UserDefinedEnum")))
		{
			Enums.Add(MakeShared<FJsonValueObject>(Entry));
			continue;
		}
		if (ClassPathMatches(AssetData, TEXT("UserDefinedStruct")))
		{
			Structs.Add(MakeShared<FJsonValueObject>(Entry));
			continue;
		}
		if (ClassPathMatches(AssetData, TEXT("InputAction")))
		{
			InputActions.Add(MakeShared<FJsonValueObject>(Entry));
			continue;
		}
		if (ClassPathMatches(AssetData, TEXT("InputMappingContext")))
		{
			if (bIncludeDetails)
			{
				if (UInputMappingContext* Ctx = Cast<UInputMappingContext>(AssetData.GetAsset()))
				{
					Entry->SetNumberField(TEXT("mapping_count"), Ctx->GetMappings().Num());
				}
			}
			InputMappings.Add(MakeShared<FJsonValueObject>(Entry));
			continue;
		}
		if (ClassPathMatches(AssetData, TEXT("DataTable")))
		{
			DataTables.Add(MakeShared<FJsonValueObject>(Entry));
			continue;
		}
		if (ClassPathMatches(AssetData, TEXT("Blueprint")))
		{
			if (UBlueprint* BP = Cast<UBlueprint>(AssetData.GetAsset()))
			{
				Entry->SetStringField(TEXT("kind"), GetBlueprintKind(BP));
				Entry->SetStringField(TEXT("parent_class"), GetNativeParentClassName(BP));
				if (BP->BlueprintType == BPTYPE_Interface)
				{
					Interfaces.Add(MakeShared<FJsonValueObject>(Entry));
					continue;
				}
			}
			else
			{
				Entry->SetStringField(TEXT("kind"), TEXT("Blueprint"));
			}
			Blueprints.Add(MakeShared<FJsonValueObject>(Entry));
		}
	}

	TSharedPtr<FJsonObject> Data = MakeShared<FJsonObject>();
	Data->SetStringField(TEXT("path"), Path);
	Data->SetArrayField(TEXT("blueprints"), Blueprints);
	Data->SetArrayField(TEXT("interfaces"), Interfaces);
	Data->SetArrayField(TEXT("widget_blueprints"), WidgetBlueprints);
	Data->SetArrayField(TEXT("enums"), Enums);
	Data->SetArrayField(TEXT("structs"), Structs);
	Data->SetArrayField(TEXT("input_actions"), InputActions);
	Data->SetArrayField(TEXT("input_mappings"), InputMappings);
	Data->SetArrayField(TEXT("data_tables"), DataTables);
	Data->SetNumberField(TEXT("total_count"),
		Blueprints.Num() + Interfaces.Num() + WidgetBlueprints.Num() + Enums.Num() + Structs.Num()
		+ InputActions.Num() + InputMappings.Num() + DataTables.Num());

	return AIUEBridgeHelpers::MakeSuccess(Data, TEXT("Blueprint project assets scanned"));
}

FAIToolResponse FAIBlueprintSchemaTools::ReadBlueprintInterface(const TSharedPtr<FJsonObject>& Params)
{
	using namespace AIBlueprintSchemaInternal;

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
	if (Blueprint->BlueprintType != BPTYPE_Interface)
	{
		return AIUEBridgeHelpers::MakeError(TEXT("Asset is not a Blueprint Interface"));
	}

	TSharedPtr<FJsonObject> Data = BuildInterfaceSummary(Blueprint, AssetPath);
	return AIUEBridgeHelpers::MakeSuccess(Data);
}

FAIToolResponse FAIBlueprintSchemaTools::CreateBlueprintInterface(const TSharedPtr<FJsonObject>& Params)
{
	const FString Name = AIUEBridgeHelpers::GetJsonStringField(Params, TEXT("name"));
	const FString PackagePath = AIUEBridgeHelpers::NormalizeAssetPath(
		AIUEBridgeHelpers::GetJsonStringField(Params, TEXT("path"), TEXT("/Game/Interfaces")));

	if (Name.IsEmpty())
	{
		return AIUEBridgeHelpers::MakeError(TEXT("Missing required field: name"));
	}

	UBlueprintFactory* Factory = NewObject<UBlueprintFactory>();
	Factory->BlueprintType = BPTYPE_Interface;

	FAssetToolsModule& AssetToolsModule = FModuleManager::LoadModuleChecked<FAssetToolsModule>(TEXT("AssetTools"));
	UObject* NewAsset = AssetToolsModule.Get().CreateAsset(Name, PackagePath, UBlueprint::StaticClass(), Factory);
	UBlueprint* InterfaceBP = Cast<UBlueprint>(NewAsset);

	if (!InterfaceBP || InterfaceBP->BlueprintType != BPTYPE_Interface)
	{
		return AIUEBridgeHelpers::MakeError(TEXT("Failed to create Blueprint Interface"));
	}

	FKismetEditorUtilities::CompileBlueprint(InterfaceBP);

	TSharedPtr<FJsonObject> Data = MakeShared<FJsonObject>();
	Data->SetStringField(TEXT("name"), Name);
	Data->SetStringField(TEXT("path"), InterfaceBP->GetPathName());
	Data->SetStringField(TEXT("kind"), TEXT("BlueprintInterface"));

	return AIUEBridgeHelpers::MakeSuccess(Data, TEXT("Blueprint Interface created successfully"));
}

FAIToolResponse FAIBlueprintSchemaTools::AddInterfaceFunction(const TSharedPtr<FJsonObject>& Params)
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
	if (Blueprint->BlueprintType != BPTYPE_Interface)
	{
		return AIUEBridgeHelpers::MakeError(TEXT("Asset is not a Blueprint Interface"));
	}

	UEdGraph* NewGraph = FBlueprintEditorUtils::CreateNewGraph(
		Blueprint,
		FName(*FunctionName),
		UEdGraph::StaticClass(),
		UEdGraphSchema_K2::StaticClass());

	if (!NewGraph)
	{
		return AIUEBridgeHelpers::MakeError(TEXT("Failed to create interface function graph"));
	}

	UClass* InterfaceClass = Blueprint->GeneratedClass ? Blueprint->GeneratedClass : Blueprint->SkeletonGeneratedClass;
	FBlueprintEditorUtils::AddInterfaceGraph(Blueprint, NewGraph, InterfaceClass);
	FKismetEditorUtilities::CompileBlueprint(Blueprint);

	TSharedPtr<FJsonObject> Data = MakeShared<FJsonObject>();
	Data->SetStringField(TEXT("asset_path"), AssetPath);
	Data->SetStringField(TEXT("function_name"), FunctionName);
	Data->SetStringField(
		TEXT("cpp_signature"),
		FString::Printf(TEXT("UFUNCTION(BlueprintCallable, BlueprintNativeEvent) void %s();"), *FunctionName));

	return AIUEBridgeHelpers::MakeSuccess(Data, TEXT("Interface function added"));
}

FAIToolResponse FAIBlueprintSchemaTools::ExportForCursor(const TSharedPtr<FJsonObject>& Params)
{
	using namespace AIBlueprintSchemaInternal;

	const FString Path = AIUEBridgeHelpers::NormalizeAssetPath(
		AIUEBridgeHelpers::GetJsonStringField(Params, TEXT("path"), TEXT("/Game")));
	const FString SingleAssetPath = AIUEBridgeHelpers::GetJsonStringField(Params, TEXT("asset_path"));
	const FString OutputFormat = AIUEBridgeHelpers::GetJsonStringField(Params, TEXT("format"), TEXT("both"));
	const bool bWriteFile = AIUEBridgeHelpers::GetJsonBoolField(Params, TEXT("write_to_file"), true);
	const int32 MaxAssets = static_cast<int32>(AIUEBridgeHelpers::GetJsonNumberField(Params, TEXT("max_assets"), 50));

	TSharedPtr<FJsonObject> SchemaRoot = MakeShared<FJsonObject>();
	SchemaRoot->SetStringField(TEXT("purpose"), TEXT("cursor_cpp_codegen"));
	SchemaRoot->SetStringField(TEXT("project_path"), Path);

	TArray<TSharedPtr<FJsonValue>> BlueprintSummaries;
	TArray<TSharedPtr<FJsonValue>> InterfaceSummaries;
	TArray<TSharedPtr<FJsonValue>> InputMappingSummaries;

	auto ProcessBlueprint = [&](UBlueprint* BP, const FString& AssetPath)
	{
		if (!BP) return;
		if (BP->BlueprintType == BPTYPE_Interface)
		{
			InterfaceSummaries.Add(MakeShared<FJsonValueObject>(BuildInterfaceSummary(BP, AssetPath)));
		}
		else if (BP->BlueprintType == BPTYPE_Normal)
		{
			BlueprintSummaries.Add(MakeShared<FJsonValueObject>(BuildBlueprintSummary(BP, AssetPath)));
		}
	};

	if (!SingleAssetPath.IsEmpty())
	{
		FString LoadError;
		if (UBlueprint* BP = AIUEBridgeHelpers::LoadBlueprintAsset(SingleAssetPath, LoadError))
		{
			ProcessBlueprint(BP, SingleAssetPath);
		}
		else
		{
			return AIUEBridgeHelpers::MakeError(LoadError);
		}
	}
	else
	{
		const FAssetRegistryModule& AssetRegistryModule = FModuleManager::LoadModuleChecked<FAssetRegistryModule>(TEXT("AssetRegistry"));
		IAssetRegistry& AssetRegistry = AssetRegistryModule.Get();
		TArray<FAssetData> AssetList;
		AssetRegistry.GetAssetsByPath(FName(*Path), AssetList, true);

		int32 Processed = 0;
		for (const FAssetData& AssetData : AssetList)
		{
			if (Processed >= MaxAssets) break;
			if (!ClassPathMatches(AssetData, TEXT("Blueprint"))) continue;

			if (UBlueprint* BP = Cast<UBlueprint>(AssetData.GetAsset()))
			{
				ProcessBlueprint(BP, AssetData.GetSoftObjectPath().ToString());
				++Processed;
			}
		}

		for (const FAssetData& AssetData : AssetList)
		{
			if (!ClassPathMatches(AssetData, TEXT("InputMappingContext"))) continue;
			if (UInputMappingContext* Ctx = Cast<UInputMappingContext>(AssetData.GetAsset()))
			{
				TSharedPtr<FJsonObject> CtxObj = MakeShared<FJsonObject>();
				CtxObj->SetStringField(TEXT("name"), Ctx->GetName());
				CtxObj->SetStringField(TEXT("path"), AssetData.GetSoftObjectPath().ToString());
				CtxObj->SetNumberField(TEXT("mapping_count"), Ctx->GetMappings().Num());
				InputMappingSummaries.Add(MakeShared<FJsonValueObject>(CtxObj));
			}
		}
	}

	SchemaRoot->SetArrayField(TEXT("blueprints"), BlueprintSummaries);
	SchemaRoot->SetArrayField(TEXT("interfaces"), InterfaceSummaries);
	SchemaRoot->SetArrayField(TEXT("input_mappings"), InputMappingSummaries);

	const FString Markdown = BuildCursorMarkdown(SchemaRoot);
	SchemaRoot->SetStringField(TEXT("cursor_markdown"), Markdown);

	FString OutputFilePath;
	if (bWriteFile)
	{
		const FString Dir = FPaths::ProjectSavedDir() / TEXT("AIUEBridge");
		IFileManager::Get().MakeDirectory(*Dir, true);
		OutputFilePath = Dir / TEXT("cursor_blueprint_context.md");
		FFileHelper::SaveStringToFile(Markdown, *OutputFilePath, FFileHelper::EEncodingOptions::ForceUTF8WithoutBOM);

		const FString JsonPath = Dir / TEXT("cursor_blueprint_context.json");
		FFileHelper::SaveStringToFile(AIUEBridgeHelpers::JsonObjectToString(SchemaRoot), *JsonPath, FFileHelper::EEncodingOptions::ForceUTF8WithoutBOM);
		SchemaRoot->SetStringField(TEXT("json_output_path"), JsonPath);
	}

	TSharedPtr<FJsonObject> Data = MakeShared<FJsonObject>();
	Data->SetObjectField(TEXT("schema"), SchemaRoot);
	if (!OutputFormat.Equals(TEXT("json"), ESearchCase::IgnoreCase))
	{
		Data->SetStringField(TEXT("markdown"), Markdown);
	}
	if (!OutputFilePath.IsEmpty())
	{
		Data->SetStringField(TEXT("markdown_output_path"), OutputFilePath);
	}
	Data->SetNumberField(TEXT("blueprint_count"), BlueprintSummaries.Num());
	Data->SetNumberField(TEXT("interface_count"), InterfaceSummaries.Num());

	return AIUEBridgeHelpers::MakeSuccess(
		Data,
		TEXT("Cursor context exported. Open markdown_output_path in Cursor or @-reference the file."));
}
