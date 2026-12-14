#include "AIWidgetTools.h"

#include "AIUEBridgeHelpers.h"
#include "AssetToolsModule.h"
#include "Blueprint/WidgetTree.h"
#include "Blueprint/UserWidget.h"
#include "Components/CanvasPanel.h"
#include "Components/PanelWidget.h"
#include "Components/TextBlock.h"
#include "Components/Widget.h"
#include "Engine/Blueprint.h"
#include "Engine/BlueprintGeneratedClass.h"
#include "Factories/BlueprintFactory.h"
#include "IAssetTools.h"
#include "Kismet2/KismetEditorUtilities.h"
#include "WidgetBlueprint.h"
#include "WidgetBlueprintFactory.h"

FAIToolResponse FAIWidgetTools::CreateWidget(const TSharedPtr<FJsonObject>& Params)
{
	const FString Name = AIUEBridgeHelpers::GetJsonStringField(Params, TEXT("name"));
	const FString PackagePath = AIUEBridgeHelpers::NormalizeAssetPath(
		AIUEBridgeHelpers::GetJsonStringField(Params, TEXT("path"), TEXT("/Game/UI")));

	if (Name.IsEmpty())
	{
		return AIUEBridgeHelpers::MakeError(TEXT("Missing required field: name"));
	}

	UWidgetBlueprintFactory* Factory = NewObject<UWidgetBlueprintFactory>();
	Factory->ParentClass = UUserWidget::StaticClass();

	FAssetToolsModule& AssetToolsModule = FModuleManager::LoadModuleChecked<FAssetToolsModule>(TEXT("AssetTools"));
	UObject* NewAsset = AssetToolsModule.Get().CreateAsset(Name, PackagePath, UWidgetBlueprint::StaticClass(), Factory);
	UWidgetBlueprint* WidgetBlueprint = Cast<UWidgetBlueprint>(NewAsset);

	if (!WidgetBlueprint)
	{
		return AIUEBridgeHelpers::MakeError(TEXT("Failed to create Widget Blueprint"));
	}

	if (!WidgetBlueprint->WidgetTree)
	{
		WidgetBlueprint->WidgetTree = NewObject<UWidgetTree>(WidgetBlueprint, TEXT("WidgetTree"), RF_Transactional);
	}

	if (!WidgetBlueprint->WidgetTree->RootWidget)
	{
		UCanvasPanel* RootCanvas = WidgetBlueprint->WidgetTree->ConstructWidget<UCanvasPanel>(UCanvasPanel::StaticClass(), TEXT("RootCanvas"));
		WidgetBlueprint->WidgetTree->RootWidget = RootCanvas;
	}

	FKismetEditorUtilities::CompileBlueprint(WidgetBlueprint);

	TSharedPtr<FJsonObject> Data = MakeShared<FJsonObject>();
	Data->SetStringField(TEXT("name"), Name);
	Data->SetStringField(TEXT("path"), WidgetBlueprint->GetPathName());
	Data->SetStringField(TEXT("root_widget"), WidgetBlueprint->WidgetTree->RootWidget
		? WidgetBlueprint->WidgetTree->RootWidget->GetName()
		: TEXT(""));

	return AIUEBridgeHelpers::MakeSuccess(Data, TEXT("Widget Blueprint created successfully"));
}

FAIToolResponse FAIWidgetTools::AddWidgetNode(const TSharedPtr<FJsonObject>& Params)
{
	const FString AssetPath = AIUEBridgeHelpers::GetJsonStringField(Params, TEXT("asset_path"));
	const FString WidgetClassName = AIUEBridgeHelpers::GetJsonStringField(Params, TEXT("widget_class"), TEXT("TextBlock"));
	const FString WidgetName = AIUEBridgeHelpers::GetJsonStringField(Params, TEXT("widget_name"));
	const FString ParentName = AIUEBridgeHelpers::GetJsonStringField(Params, TEXT("parent_name"));

	if (AssetPath.IsEmpty() || WidgetName.IsEmpty())
	{
		return AIUEBridgeHelpers::MakeError(TEXT("Missing required fields: asset_path, widget_name"));
	}

	FSoftObjectPath ObjectPath(AssetPath);
	UWidgetBlueprint* WidgetBlueprint = Cast<UWidgetBlueprint>(ObjectPath.TryLoad());
	if (!WidgetBlueprint || !WidgetBlueprint->WidgetTree)
	{
		return AIUEBridgeHelpers::MakeError(FString::Printf(TEXT("Widget Blueprint not found: %s"), *AssetPath));
	}

	UClass* WidgetClass = AIUEBridgeHelpers::FindClassByName(WidgetClassName);
	if (!WidgetClass || !WidgetClass->IsChildOf(UWidget::StaticClass()))
	{
		WidgetClass = UTextBlock::StaticClass();
	}

	UWidget* NewWidget = WidgetBlueprint->WidgetTree->ConstructWidget<UWidget>(WidgetClass, FName(*WidgetName));
	if (!NewWidget)
	{
		return AIUEBridgeHelpers::MakeError(TEXT("Failed to construct widget node"));
	}

	UPanelWidget* ParentPanel = nullptr;
	if (!ParentName.IsEmpty())
	{
		UWidget* ParentWidget = WidgetBlueprint->WidgetTree->FindWidget(FName(*ParentName));
		ParentPanel = Cast<UPanelWidget>(ParentWidget);
	}

	if (!ParentPanel)
	{
		ParentPanel = Cast<UPanelWidget>(WidgetBlueprint->WidgetTree->RootWidget);
	}

	if (!ParentPanel)
	{
		return AIUEBridgeHelpers::MakeError(TEXT("No valid parent panel widget found"));
	}

	ParentPanel->AddChild(NewWidget);
	WidgetBlueprint->MarkPackageDirty();
	const bool bCompile = AIUEBridgeHelpers::GetJsonBoolField(Params, TEXT("compile"), true);
	if (bCompile)
	{
		FKismetEditorUtilities::CompileBlueprint(WidgetBlueprint);
	}

	TSharedPtr<FJsonObject> Data = MakeShared<FJsonObject>();
	Data->SetStringField(TEXT("asset_path"), AssetPath);
	Data->SetStringField(TEXT("widget_name"), WidgetName);
	Data->SetStringField(TEXT("widget_class"), WidgetClass->GetName());
	Data->SetStringField(TEXT("parent_name"), ParentPanel->GetName());
	Data->SetBoolField(TEXT("compiled"), bCompile);

	return AIUEBridgeHelpers::MakeSuccess(Data, TEXT("Widget node added successfully"));
}
