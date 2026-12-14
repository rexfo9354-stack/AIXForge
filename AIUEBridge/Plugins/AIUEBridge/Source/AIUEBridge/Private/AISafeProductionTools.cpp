#include "AISafeProductionTools.h"

#include "AIUEBridge.h"
#include "AIUEBridgeHelpers.h"

#include "AssetImportTask.h"
#include "AssetRegistry/AssetRegistryModule.h"
#include "AssetToolsModule.h"
#include "Components/MeshComponent.h"
#include "Editor.h"
#include "FileHelpers.h"
#include "Factories/MaterialFactoryNew.h"
#include "HAL/FileManager.h"
#include "ImageUtils.h"
#include "Materials/Material.h"
#include "Materials/MaterialExpressionConstant.h"
#include "Materials/MaterialExpressionTextureSampleParameter.h"
#include "Materials/MaterialExpressionTextureSampleParameter2D.h"
#include "Materials/MaterialInstanceConstant.h"
#include "Materials/MaterialInterface.h"
#include "Engine/Level.h"
#include "Engine/StaticMeshActor.h"
#include "EngineUtils.h"
#include "Misc/App.h"
#include "Misc/EngineVersion.h"
#include "Misc/FileHelper.h"
#include "Misc/PackageName.h"
#include "UnrealClient.h"
#include "WorldPartition/ActorDescContainer.h"
#include "WorldPartition/WorldPartition.h"

namespace
{
	FAIToolResponse MakeErrorWithCode(
		const FString& ErrorCode,
		const FString& Message,
		const TSharedPtr<FJsonObject>& Data = nullptr)
	{
		FAIToolResponse Response;
		Response.bSuccess = false;
		Response.Message = Message;
		Response.ErrorCode = ErrorCode;
		Response.Data = Data;
		return Response;
	}

	bool ValidateEditorContext(FString& OutError)
	{
		if (!GEditor)
		{
			OutError = TEXT("Editor not available (GEditor is null)");
			return false;
		}
		if (FPaths::GetProjectFilePath().IsEmpty())
		{
			OutError = TEXT("No project loaded");
			return false;
		}
		return true;
	}

	/** 仅允许 /Game/ 下的合法长包名路径。 */
	bool ValidateContentPackagePath(const FString& InPath, FString& OutError)
	{
		FString Path = InPath;
		Path.TrimStartAndEndInline();
		if (!Path.StartsWith(TEXT("/Game/")))
		{
			OutError = FString::Printf(TEXT("Package path must be under /Game/, got: %s"), *InPath);
			return false;
		}
		if (Path.Contains(TEXT("..")) || Path.Contains(TEXT("\\")) || Path.Contains(TEXT(".")))
		{
			OutError = FString::Printf(TEXT("Package path contains invalid segments: %s"), *InPath);
			return false;
		}
		if (!FPackageName::IsValidLongPackageName(Path))
		{
			OutError = FString::Printf(TEXT("Invalid long package name: %s"), *Path);
			return false;
		}
		return true;
	}

	/** 把材质赋给当前关卡里静态网格名称匹配的物体。不保存关卡。 */
	bool ApplyMaterialToNamedMeshes(
		UMaterialInterface* Material,
		const TArray<FString>& MeshNames,
		TArray<FString>& OutActors,
		FString& OutError)
	{
		UWorld* World = GEditor ? GEditor->GetEditorWorldContext().World() : nullptr;
		if (!World)
		{
			OutError = TEXT("No editor world");
			return false;
		}
		for (TActorIterator<AStaticMeshActor> It(World); It; ++It)
		{
			UStaticMeshComponent* Component = It->GetStaticMeshComponent();
			UStaticMesh* Mesh = Component ? Component->GetStaticMesh() : nullptr;
			if (!Mesh || !MeshNames.Contains(Mesh->GetName()))
			{
				continue;
			}
			Component->Modify();
			Component->SetMaterial(0, Material);
			OutActors.Add(It->GetActorLabel());
		}
		if (OutActors.Num() == 0)
		{
			OutError = TEXT("No static mesh actors matched mesh_names");
			return false;
		}
		return true;
	}

	/** 资产名：字母/数字/下划线，非空。 */
	bool ValidateAssetName(const FString& Name, FString& OutError)
	{
		if (Name.IsEmpty())
		{
			OutError = TEXT("Asset name is empty");
			return false;
		}
		for (const TCHAR C : Name)
		{
			if (!FChar::IsAlnum(C) && C != TEXT('_'))
			{
				OutError = FString::Printf(TEXT("Asset name contains invalid character: %s"), *Name);
				return false;
			}
		}
		return true;
	}

	bool AssetExists(const FString& PackagePath, const FString& AssetName)
	{
		const FString ObjectPath = PackagePath / AssetName + TEXT(".") + AssetName;
		const FAssetRegistryModule& AssetRegistryModule =
			FModuleManager::LoadModuleChecked<FAssetRegistryModule>(TEXT("AssetRegistry"));
		return AssetRegistryModule.Get().GetAssetByObjectPath(FSoftObjectPath(ObjectPath)).IsValid();
	}

	bool SavePackageForAsset(const FString& PackageName, FString& OutError)
	{
		UPackage* Package = FindPackage(nullptr, *PackageName);
		if (!Package)
		{
			Package = LoadPackage(nullptr, *PackageName, LOAD_None);
		}
		if (!Package)
		{
			OutError = FString::Printf(TEXT("Package not found: %s"), *PackageName);
			return false;
		}
		TArray<UPackage*> PackagesToSave{Package};
		FEditorFileUtils::PromptForCheckoutAndSave(PackagesToSave, false, false);
		return true;
	}

	/** 对象路径 -> 包名（去掉 .ObjectName 后缀）。 */
	FString PackageNameFromAssetPath(const FString& AssetPath)
	{
		FString PackageName = AssetPath;
		int32 DotIndex = INDEX_NONE;
		if (PackageName.FindChar(TEXT('.'), DotIndex))
		{
			PackageName.LeftInline(DotIndex);
		}
		return PackageName;
	}

	/** 接受包路径或完整对象路径；仅包路径时补上同名 Object 后缀。 */
	FString NormalizeObjectPathForLoad(const FString& AssetPath)
	{
		FString Normalized = AssetPath;
		Normalized.TrimStartAndEndInline();
		Normalized.ReplaceInline(TEXT("\\"), TEXT("/"));
		if (Normalized.Contains(TEXT(".")))
		{
			return Normalized;
		}
		FString ObjectName;
		int32 SlashIndex = INDEX_NONE;
		if (Normalized.FindLastChar(TEXT('/'), SlashIndex))
		{
			ObjectName = Normalized.Mid(SlashIndex + 1);
		}
		else
		{
			ObjectName = Normalized;
		}
		return ObjectName.IsEmpty() ? Normalized : Normalized + TEXT(".") + ObjectName;
	}

	/** 取路径末段的资产名，去掉 M_ 前缀与 _Mat 后缀，便于模糊匹配材质。 */
	FString MaterialNameKey(const FString& AssetPath)
	{
		FString Name = AssetPath;
		int32 SlashIndex = INDEX_NONE;
		if (Name.FindLastChar(TEXT('/'), SlashIndex))
		{
			Name = Name.Mid(SlashIndex + 1);
		}
		int32 DotIndex = INDEX_NONE;
		if (Name.FindChar(TEXT('.'), DotIndex))
		{
			Name.LeftInline(DotIndex);
		}
		Name.TrimStartAndEndInline();
		if (Name.StartsWith(TEXT("M_"), ESearchCase::IgnoreCase) && Name.Len() > 2)
		{
			Name = Name.Mid(2);
		}
		if (Name.EndsWith(TEXT("_Mat"), ESearchCase::IgnoreCase) && Name.Len() > 4)
		{
			Name = Name.Left(Name.Len() - 4);
		}
		return Name;
	}

	FExpressionInput* FindMaterialInput(UMaterial* Material, const FString& Property, int32& OutSampleOutput)
	{
		UMaterialEditorOnlyData* EditorData = Material ? Material->GetEditorOnlyData() : nullptr;
		if (!EditorData)
		{
			return nullptr;
		}
		OutSampleOutput = 0;
		if (Property == TEXT("BaseColor")) return &EditorData->BaseColor;
		if (Property == TEXT("EmissiveColor")) return &EditorData->EmissiveColor;
		if (Property == TEXT("Normal")) return &EditorData->Normal;
		OutSampleOutput = 1;
		if (Property == TEXT("Metallic")) return &EditorData->Metallic;
		if (Property == TEXT("Specular")) return &EditorData->Specular;
		if (Property == TEXT("Roughness")) return &EditorData->Roughness;
		if (Property == TEXT("AmbientOcclusion")) return &EditorData->AmbientOcclusion;
		return nullptr;
	}
}

FAIToolResponse FAISafeProductionTools::GetProjectInfo(const TSharedPtr<FJsonObject>& Params)
{
	FString Error;
	if (!ValidateEditorContext(Error))
	{
		return MakeErrorWithCode(TEXT("PROJECT_NOT_LOADED"), Error);
	}

	TSharedPtr<FJsonObject> Data = MakeShared<FJsonObject>();
	Data->SetStringField(TEXT("project_name"), FApp::GetProjectName());
	Data->SetStringField(TEXT("project_file"), FPaths::GetProjectFilePath());
	Data->SetStringField(TEXT("project_dir"), FPaths::ProjectDir());
	Data->SetStringField(TEXT("content_dir"), FPaths::ProjectContentDir());
	Data->SetStringField(TEXT("engine_version"), FEngineVersion::Current().ToString());
	return AIUEBridgeHelpers::MakeSuccess(Data);
}

FAIToolResponse FAISafeProductionTools::ImportTexture(const TSharedPtr<FJsonObject>& Params)
{
	using namespace AIUEBridgeHelpers;

	FString Error;
	if (!ValidateEditorContext(Error))
	{
		return MakeErrorWithCode(TEXT("PROJECT_NOT_LOADED"), Error);
	}

	const FString FilePath = GetJsonStringField(Params, TEXT("file_path"));
	const FString PackagePath = GetJsonStringField(Params, TEXT("package_path"));
	const FString AssetName = GetJsonStringField(Params, TEXT("asset_name"));
	const bool bOverwrite = GetJsonBoolField(Params, TEXT("overwrite"), false);
	const bool bSave = GetJsonBoolField(Params, TEXT("save"), true);

	if (!ValidateContentPackagePath(PackagePath, Error) || !ValidateAssetName(AssetName, Error))
	{
		return MakeErrorWithCode(TEXT("PATH_OUTSIDE_CONTENT"), Error);
	}

	const FString FullFilePath = FPaths::ConvertRelativePathToFull(FilePath);
	if (FullFilePath.IsEmpty() || !FPaths::FileExists(FullFilePath))
	{
		return MakeErrorWithCode(TEXT("SOURCE_NOT_FOUND"),
			FString::Printf(TEXT("Source file not found: %s"), *FilePath));
	}

	static const TSet<FString> AllowedExtensions = {
		TEXT("png"), TEXT("jpg"), TEXT("jpeg"), TEXT("bmp"), TEXT("tga"), TEXT("exr")
	};
	const FString Extension = FPaths::GetExtension(FullFilePath).ToLower();
	if (!AllowedExtensions.Contains(Extension))
	{
		return MakeErrorWithCode(TEXT("SOURCE_TYPE_UNSUPPORTED"),
			FString::Printf(TEXT("Unsupported texture extension: .%s"), *Extension));
	}

	if (!bOverwrite && AssetExists(PackagePath, AssetName))
	{
		return MakeErrorWithCode(TEXT("ASSET_EXISTS"),
			FString::Printf(TEXT("Asset already exists: %s/%s (set overwrite=true to replace)"), *PackagePath, *AssetName));
	}

	UAssetImportTask* Task = NewObject<UAssetImportTask>();
	Task->AddToRoot();
	Task->Filename = FullFilePath;
	Task->DestinationPath = PackagePath;
	Task->DestinationName = AssetName;
	Task->bReplaceExisting = bOverwrite;
	Task->bReplaceExistingSettings = false;
	Task->bAutomated = true;
	Task->bSave = bSave;

	IAssetTools& AssetTools = FModuleManager::LoadModuleChecked<FAssetToolsModule>(TEXT("AssetTools")).Get();
	AssetTools.ImportAssetTasks({Task});

	const TArray<FString> Imported = Task->ImportedObjectPaths;
	Task->RemoveFromRoot();

	if (Imported.Num() == 0)
	{
		return MakeErrorWithCode(TEXT("IMPORT_FAILED"),
			FString::Printf(TEXT("Import produced no assets: %s"), *FullFilePath));
	}

	TArray<TSharedPtr<FJsonValue>> ImportedJson;
	for (const FString& Path : Imported)
	{
		ImportedJson.Add(MakeShared<FJsonValueString>(Path));
	}

	TSharedPtr<FJsonObject> Data = MakeShared<FJsonObject>();
	Data->SetArrayField(TEXT("imported"), ImportedJson);
	Data->SetStringField(TEXT("package_path"), PackagePath);
	Data->SetStringField(TEXT("asset_path"), Imported[0]);
	Data->SetBoolField(TEXT("saved"), bSave);
	return MakeSuccess(Data, FString::Printf(TEXT("Imported %d asset(s)"), Imported.Num()));
}

FAIToolResponse FAISafeProductionTools::ImportModel(const TSharedPtr<FJsonObject>& Params)
{
	using namespace AIUEBridgeHelpers;

	FString Error;
	if (!ValidateEditorContext(Error))
	{
		return MakeErrorWithCode(TEXT("PROJECT_NOT_LOADED"), Error);
	}

	const FString FilePath = GetJsonStringField(Params, TEXT("file_path"));
	const FString PackagePath = GetJsonStringField(Params, TEXT("package_path"));
	const FString AssetName = GetJsonStringField(Params, TEXT("asset_name"));
	const bool bOverwrite = GetJsonBoolField(Params, TEXT("overwrite"), false);
	const bool bSave = GetJsonBoolField(Params, TEXT("save"), true);

	if (!ValidateContentPackagePath(PackagePath, Error) || !ValidateAssetName(AssetName, Error))
	{
		return MakeErrorWithCode(TEXT("PATH_OUTSIDE_CONTENT"), Error);
	}

	const FString FullFilePath = FPaths::ConvertRelativePathToFull(FilePath);
	if (FullFilePath.IsEmpty() || !FPaths::FileExists(FullFilePath))
	{
		return MakeErrorWithCode(TEXT("SOURCE_NOT_FOUND"),
			FString::Printf(TEXT("Source file not found: %s"), *FilePath));
	}

	static const TSet<FString> AllowedExtensions = {
		TEXT("glb"), TEXT("gltf"), TEXT("fbx"), TEXT("obj")
	};
	const FString Extension = FPaths::GetExtension(FullFilePath).ToLower();
	if (!AllowedExtensions.Contains(Extension))
	{
		return MakeErrorWithCode(TEXT("SOURCE_TYPE_UNSUPPORTED"),
			FString::Printf(TEXT("Unsupported model extension: .%s"), *Extension));
	}

	if (!bOverwrite && AssetExists(PackagePath, AssetName))
	{
		return MakeErrorWithCode(TEXT("ASSET_EXISTS"),
			FString::Printf(TEXT("Asset already exists: %s/%s (set overwrite=true to replace)"), *PackagePath, *AssetName));
	}

	UAssetImportTask* Task = NewObject<UAssetImportTask>();
	Task->AddToRoot();
	Task->Filename = FullFilePath;
	Task->DestinationPath = PackagePath;
	Task->DestinationName = AssetName;
	Task->bReplaceExisting = bOverwrite;
	Task->bReplaceExistingSettings = false;
	Task->bAutomated = true;
	Task->bSave = bSave;

	IAssetTools& AssetTools = FModuleManager::LoadModuleChecked<FAssetToolsModule>(TEXT("AssetTools")).Get();
	AssetTools.ImportAssetTasks({Task});

	const TArray<FString> Imported = Task->ImportedObjectPaths;
	Task->RemoveFromRoot();

	if (Imported.Num() == 0)
	{
		return MakeErrorWithCode(TEXT("IMPORT_FAILED"),
			FString::Printf(TEXT("Import produced no assets: %s (check glTF/FBX importer plugin)"), *FullFilePath));
	}

	// glTF 会同时产出材质与贴图，优先回传 StaticMesh 供平台记录。
	FString MainAssetPath = Imported[0];
	for (const FString& Path : Imported)
	{
		if (Path.Contains(TEXT(".StaticMesh")))
		{
			MainAssetPath = Path;
			break;
		}
	}

	TArray<TSharedPtr<FJsonValue>> ImportedJson;
	for (const FString& Path : Imported)
	{
		ImportedJson.Add(MakeShared<FJsonValueString>(Path));
	}

	TSharedPtr<FJsonObject> Data = MakeShared<FJsonObject>();
	Data->SetArrayField(TEXT("imported"), ImportedJson);
	Data->SetStringField(TEXT("package_path"), PackagePath);
	Data->SetStringField(TEXT("asset_path"), MainAssetPath);
	Data->SetStringField(TEXT("object_path"), MainAssetPath);
	Data->SetBoolField(TEXT("saved"), bSave);
	return MakeSuccess(Data, FString::Printf(TEXT("Imported %d asset(s)"), Imported.Num()));
}

FAIToolResponse FAISafeProductionTools::CreateMaterialFromTexture(const TSharedPtr<FJsonObject>& Params)
{
	using namespace AIUEBridgeHelpers;

	FString Error;
	if (!ValidateEditorContext(Error))
	{
		return MakeErrorWithCode(TEXT("PROJECT_NOT_LOADED"), Error);
	}

	const FString MaterialName = GetJsonStringField(Params, TEXT("material_name"));
	const FString PackagePath = GetJsonStringField(Params, TEXT("package_path"));
	const FString TexturePath = GetJsonStringField(Params, TEXT("texture_path"));
	const bool bOverwrite = GetJsonBoolField(Params, TEXT("overwrite"), false);
	const bool bSave = GetJsonBoolField(Params, TEXT("save"), false);

	if (!ValidateContentPackagePath(PackagePath, Error) || !ValidateAssetName(MaterialName, Error))
	{
		return MakeErrorWithCode(TEXT("PATH_OUTSIDE_CONTENT"), Error);
	}

	UTexture* Texture = LoadObject<UTexture>(nullptr, *TexturePath);
	if (!Texture)
	{
		return MakeErrorWithCode(TEXT("ASSET_NOT_FOUND"),
			FString::Printf(TEXT("Texture not found: %s"), *TexturePath));
	}

	if (!bOverwrite && AssetExists(PackagePath, MaterialName))
	{
		return MakeErrorWithCode(TEXT("ASSET_EXISTS"),
			FString::Printf(TEXT("Asset already exists: %s/%s (set overwrite=true to replace)"), *PackagePath, *MaterialName));
	}

	IAssetTools& AssetTools = FModuleManager::LoadModuleChecked<FAssetToolsModule>(TEXT("AssetTools")).Get();
	UMaterialFactoryNew* Factory = NewObject<UMaterialFactoryNew>();
	UObject* Created = AssetTools.CreateAsset(MaterialName, PackagePath, UMaterial::StaticClass(), Factory);
	UMaterial* Material = Cast<UMaterial>(Created);
	if (!Material)
	{
		return MakeErrorWithCode(TEXT("CREATE_FAILED"),
			FString::Printf(TEXT("Failed to create material: %s/%s"), *PackagePath, *MaterialName));
	}

	// 受控模板：TextureSampleParameter2D(BaseColorTexture) -> BaseColor；Roughness=0.8 / Metallic=0 常量。
	// 注意：必须使用具体子类 TextureSampleParameter2D，抽象基类 NewObject 会触发 ensure 崩溃。
	UMaterialExpressionTextureSampleParameter2D* TexExpr = NewObject<UMaterialExpressionTextureSampleParameter2D>(Material);
	TexExpr->ParameterName = TEXT("BaseColorTexture");
	TexExpr->Texture = Texture;
	Material->GetExpressionCollection().AddExpression(TexExpr);
	Material->GetEditorOnlyData()->BaseColor.Connect(0, TexExpr);

	UMaterialExpressionConstant* RoughnessExpr = NewObject<UMaterialExpressionConstant>(Material);
	RoughnessExpr->R = 0.8f;
	Material->GetExpressionCollection().AddExpression(RoughnessExpr);
	Material->GetEditorOnlyData()->Roughness.Connect(0, RoughnessExpr);

	UMaterialExpressionConstant* MetallicExpr = NewObject<UMaterialExpressionConstant>(Material);
	MetallicExpr->R = 0.0f;
	Material->GetExpressionCollection().AddExpression(MetallicExpr);
	Material->GetEditorOnlyData()->Metallic.Connect(0, MetallicExpr);

	Material->PreEditChange(nullptr);
	Material->PostEditChange();
	Material->MarkPackageDirty();

	const FString AssetPath = Material->GetPathName();

	if (bSave)
	{
		FString SaveError;
		if (!SavePackageForAsset(Material->GetOutermost()->GetName(), SaveError))
		{
			return MakeErrorWithCode(TEXT("SAVE_FAILED"), SaveError);
		}
	}

	TSharedPtr<FJsonObject> Data = MakeShared<FJsonObject>();
	Data->SetStringField(TEXT("asset_path"), AssetPath);
	Data->SetStringField(TEXT("package_path"), PackagePath);
	Data->SetStringField(TEXT("texture_path"), TexturePath);
	Data->SetBoolField(TEXT("saved"), bSave);
	return MakeSuccess(Data, FString::Printf(TEXT("Material created: %s"), *AssetPath));
}

FAIToolResponse FAISafeProductionTools::AddMaterialTextureSample(const TSharedPtr<FJsonObject>& Params)
{
	using namespace AIUEBridgeHelpers;

	FString Error;
	if (!ValidateEditorContext(Error))
	{
		return MakeErrorWithCode(TEXT("PROJECT_NOT_LOADED"), Error);
	}

	const FString MaterialPath = GetJsonStringField(Params, TEXT("material_path"));
	const FString TexturePath = GetJsonStringField(Params, TEXT("texture_path"));
	const FString Property = GetJsonStringField(Params, TEXT("material_property"));
	FString ParameterName = GetJsonStringField(Params, TEXT("parameter_name"));
	const bool bOverwrite = GetJsonBoolField(Params, TEXT("overwrite"), false);
	const bool bSave = GetJsonBoolField(Params, TEXT("save"), true);
	if (ParameterName.IsEmpty())
	{
		ParameterName = Property + TEXT("Texture");
	}

	if (MaterialPath.IsEmpty() || TexturePath.IsEmpty() || Property.IsEmpty())
	{
		return MakeErrorWithCode(
			TEXT("VALIDATION_ERROR"),
			TEXT("material_path, texture_path and material_property are required"));
	}

	UMaterial* Material = LoadObject<UMaterial>(nullptr, *MaterialPath);
	if (!Material)
	{
		return MakeErrorWithCode(TEXT("ASSET_NOT_FOUND"),
			FString::Printf(TEXT("Material not found: %s"), *MaterialPath));
	}
	UTexture* Texture = LoadObject<UTexture>(nullptr, *TexturePath);
	if (!Texture)
	{
		return MakeErrorWithCode(TEXT("ASSET_NOT_FOUND"),
			FString::Printf(TEXT("Texture not found: %s"), *TexturePath));
	}

	int32 SampleOutput = 0;
	FExpressionInput* Input = FindMaterialInput(Material, Property, SampleOutput);
	if (!Input)
	{
		return MakeErrorWithCode(
			TEXT("VALIDATION_ERROR"),
			TEXT("material_property must be BaseColor, Metallic, Specular, Roughness, Normal, EmissiveColor or AmbientOcclusion"));
	}
	if (Input->Expression && !bOverwrite)
	{
		TSharedPtr<FJsonObject> Data = MakeShared<FJsonObject>();
		Data->SetStringField(TEXT("material_path"), Material->GetPathName());
		Data->SetStringField(TEXT("material_property"), Property);
		Data->SetBoolField(TEXT("changed"), false);
		return MakeErrorWithCode(
			TEXT("MATERIAL_INPUT_ALREADY_SET"),
			FString::Printf(TEXT("%s is already connected; pass overwrite=true to replace it"), *Property),
			Data);
	}

	UMaterialExpressionTextureSampleParameter2D* Sample = nullptr;
	for (UMaterialExpression* Expression : Material->GetExpressionCollection().Expressions)
	{
		UMaterialExpressionTextureSampleParameter2D* Existing =
			Cast<UMaterialExpressionTextureSampleParameter2D>(Expression);
		if (Existing && Existing->ParameterName == FName(*ParameterName))
		{
			Sample = Existing;
			break;
		}
	}
	const bool bCreated = Sample == nullptr;
	if (!Sample)
	{
		Sample = NewObject<UMaterialExpressionTextureSampleParameter2D>(Material);
		Sample->ParameterName = FName(*ParameterName);
		Material->GetExpressionCollection().AddExpression(Sample);
	}
	else if (!bOverwrite)
	{
		return MakeErrorWithCode(
			TEXT("MATERIAL_INPUT_ALREADY_SET"),
			FString::Printf(TEXT("Texture parameter already exists: %s"), *ParameterName));
	}
	Sample->Texture = Texture;
	Input->Connect(SampleOutput, Sample);
	Material->PreEditChange(nullptr);
	Material->PostEditChange();
	Material->MarkPackageDirty();

	bool bSaved = false;
	if (bSave)
	{
		FString SaveError;
		if (!SavePackageForAsset(Material->GetOutermost()->GetName(), SaveError))
		{
			return MakeErrorWithCode(TEXT("SAVE_FAILED"), SaveError);
		}
		bSaved = true;
	}

	TSharedPtr<FJsonObject> Data = MakeShared<FJsonObject>();
	Data->SetStringField(TEXT("material_path"), Material->GetPathName());
	Data->SetStringField(TEXT("texture_path"), Texture->GetPathName());
	Data->SetStringField(TEXT("material_property"), Property);
	Data->SetStringField(TEXT("parameter_name"), ParameterName);
	Data->SetNumberField(TEXT("sample_output"), SampleOutput);
	Data->SetBoolField(TEXT("created_expression"), bCreated);
	Data->SetBoolField(TEXT("saved"), bSaved);
	return MakeSuccess(Data, FString::Printf(TEXT("Connected %s on %s"), *Property, *Material->GetName()));
}

FAIToolResponse FAISafeProductionTools::SetMaterialTextureParameter(const TSharedPtr<FJsonObject>& Params)
{
	using namespace AIUEBridgeHelpers;

	FString Error;
	if (!ValidateEditorContext(Error))
	{
		return MakeErrorWithCode(TEXT("PROJECT_NOT_LOADED"), Error);
	}

	const FString MaterialPath = GetJsonStringField(Params, TEXT("material_path"));
	const FString ParameterName = GetJsonStringField(Params, TEXT("parameter_name"));
	const FString TexturePath = GetJsonStringField(Params, TEXT("texture_path"));

	if (MaterialPath.IsEmpty() || ParameterName.IsEmpty())
	{
		return MakeErrorWithCode(TEXT("VALIDATION_ERROR"), TEXT("material_path and parameter_name are required"));
	}

	UTexture* Texture = LoadObject<UTexture>(nullptr, *TexturePath);
	if (!Texture)
	{
		return MakeErrorWithCode(TEXT("ASSET_NOT_FOUND"),
			FString::Printf(TEXT("Texture not found: %s"), *TexturePath));
	}

	UObject* Asset = LoadObject<UObject>(nullptr, *MaterialPath);
	if (!Asset)
	{
		return MakeErrorWithCode(TEXT("ASSET_NOT_FOUND"),
			FString::Printf(TEXT("Material asset not found: %s"), *MaterialPath));
	}

	if (UMaterial* Material = Cast<UMaterial>(Asset))
	{
		bool bFound = false;
		for (UMaterialExpression* Expr : Material->GetExpressionCollection().Expressions)
		{
			if (UMaterialExpressionTextureSampleParameter* TexParam = Cast<UMaterialExpressionTextureSampleParameter>(Expr))
			{
				if (TexParam->ParameterName == FName(*ParameterName))
				{
					TexParam->Texture = Texture;
					bFound = true;
					break;
				}
			}
		}
		if (!bFound)
		{
			return MakeErrorWithCode(TEXT("PARAMETER_NOT_FOUND"),
				FString::Printf(TEXT("Texture parameter '%s' not found in material: %s"), *ParameterName, *MaterialPath));
		}
		Material->PreEditChange(nullptr);
		Material->PostEditChange();
		Material->MarkPackageDirty();
	}
	else if (UMaterialInstanceConstant* Instance = Cast<UMaterialInstanceConstant>(Asset))
	{
		Instance->SetTextureParameterValueEditorOnly(FName(*ParameterName), Texture);
		Instance->PostEditChange();
		Instance->MarkPackageDirty();
	}
	else
	{
		return MakeErrorWithCode(TEXT("UNSUPPORTED_ASSET_TYPE"),
			FString::Printf(TEXT("Asset is not a material or material instance: %s"), *MaterialPath));
	}

	TSharedPtr<FJsonObject> Data = MakeShared<FJsonObject>();
	Data->SetStringField(TEXT("material_path"), MaterialPath);
	Data->SetStringField(TEXT("parameter_name"), ParameterName);
	Data->SetStringField(TEXT("texture_path"), TexturePath);

	const TArray<TSharedPtr<FJsonValue>>* MeshNameValues = nullptr;
	TArray<FString> MeshNames;
	if (Params->TryGetArrayField(TEXT("mesh_names"), MeshNameValues) && MeshNameValues)
	{
		for (const TSharedPtr<FJsonValue>& Value : *MeshNameValues)
		{
			FString MeshName;
			if (Value.IsValid() && Value->TryGetString(MeshName) && !MeshName.IsEmpty())
			{
				MeshNames.Add(MeshName);
			}
		}
	}
	if (MeshNames.Num() > 0)
	{
		TArray<FString> Actors;
		FString ApplyError;
		if (!ApplyMaterialToNamedMeshes(Cast<UMaterialInterface>(Asset), MeshNames, Actors, ApplyError))
		{
			return MakeErrorWithCode(TEXT("MESH_NOT_FOUND"), ApplyError);
		}
		TArray<TSharedPtr<FJsonValue>> ActorValues;
		for (const FString& ActorLabel : Actors)
		{
			ActorValues.Add(MakeShared<FJsonValueString>(ActorLabel));
		}
		Data->SetArrayField(TEXT("actors"), ActorValues);
		Data->SetBoolField(TEXT("level_saved"), false);
	}
	return MakeSuccess(Data, TEXT("Texture parameter updated"));
}

FAIToolResponse FAISafeProductionTools::SetActorMaterial(const TSharedPtr<FJsonObject>& Params)
{
	using namespace AIUEBridgeHelpers;

	FString Error;
	if (!ValidateEditorContext(Error))
	{
		return MakeErrorWithCode(TEXT("PROJECT_NOT_LOADED"), Error);
	}

	const FString ActorLabel = GetJsonStringField(Params, TEXT("actor_label"));
	const FString MaterialPath = GetJsonStringField(Params, TEXT("material_path"));
	const int32 SlotIndex = static_cast<int32>(GetJsonNumberField(Params, TEXT("slot_index"), 0.0));
	const bool bSaveLevel = GetJsonBoolField(Params, TEXT("save_level"), true);

	if (ActorLabel.IsEmpty() || MaterialPath.IsEmpty())
	{
		return MakeErrorWithCode(TEXT("VALIDATION_ERROR"), TEXT("actor_label and material_path are required"));
	}
	if (SlotIndex < 0)
	{
		return MakeErrorWithCode(TEXT("VALIDATION_ERROR"), TEXT("slot_index must be >= 0"));
	}

	FString NormalizedMaterialPath = NormalizeObjectPathForLoad(MaterialPath);
	if (!NormalizedMaterialPath.StartsWith(TEXT("/")))
	{
		NormalizedMaterialPath = TEXT("/Game/") + NormalizedMaterialPath;
	}
	if (!ValidateContentPackagePath(PackageNameFromAssetPath(NormalizedMaterialPath), Error))
	{
		return MakeErrorWithCode(TEXT("PATH_OUTSIDE_CONTENT"), Error);
	}

	UMaterialInterface* Material = LoadObject<UMaterialInterface>(nullptr, *NormalizedMaterialPath);
	FString ResolvedMaterialPath = Material ? Material->GetPathName() : FString();
	if (!Material)
	{
		// LLM 可能只给出近似材质名（例如 M_AIUEBridge_00004_），自动解析到已有材质。
		// 同名候选可能分布在多个目录，优先选择与请求路径目录前缀最接近的资产。
		const FString RequestedKey = MaterialNameKey(MaterialPath);
		const FString RequestedPackage = PackageNameFromAssetPath(NormalizedMaterialPath);
		FString RequestedAssetName = NormalizedMaterialPath;
		int32 RequestedSlash = INDEX_NONE;
		if (RequestedAssetName.FindLastChar(TEXT('/'), RequestedSlash))
		{
			RequestedAssetName = RequestedAssetName.Mid(RequestedSlash + 1);
		}
		int32 RequestedDot = INDEX_NONE;
		if (RequestedAssetName.FindChar(TEXT('.'), RequestedDot))
		{
			RequestedAssetName.LeftInline(RequestedDot);
		}
		TArray<FString> RequestedParts;
		RequestedPackage.ParseIntoArray(RequestedParts, TEXT("/"), true);

		FAssetRegistryModule& RegistryModule = FModuleManager::LoadModuleChecked<FAssetRegistryModule>(TEXT("AssetRegistry"));
		TArray<FAssetData> MaterialAssets;
		RegistryModule.Get().GetAssetsByClass(
			UMaterialInterface::StaticClass()->GetClassPathName(), MaterialAssets, true);
		TArray<FAssetData> CandidateAssets;
		TArray<int32> CandidateScores;
		for (const FAssetData& Asset : MaterialAssets)
		{
			const FString AssetName = Asset.AssetName.ToString();
			const FString CandidateKey = MaterialNameKey(AssetName);
			const bool bExactKey = CandidateKey == RequestedKey;
			const bool bPartialKey = !RequestedKey.IsEmpty() &&
				(CandidateKey.Contains(RequestedKey) || RequestedKey.Contains(CandidateKey));
			if (!bExactKey && !bPartialKey)
			{
				continue;
			}

			TArray<FString> CandidateParts;
			Asset.PackageName.ToString().ParseIntoArray(CandidateParts, TEXT("/"), true);
			int32 CommonParts = 0;
			while (CommonParts < RequestedParts.Num() && CommonParts < CandidateParts.Num() &&
				RequestedParts[CommonParts] == CandidateParts[CommonParts])
			{
				++CommonParts;
			}
			const int32 Score = (bExactKey ? 100 : 10) + CommonParts * 10 +
				(AssetName == RequestedAssetName ? 5 : 0);
			CandidateAssets.Add(Asset);
			CandidateScores.Add(Score);
		}

		int32 BestIndex = INDEX_NONE;
		int32 BestScore = INDEX_NONE;
		int32 BestCount = 0;
		for (int32 Index = 0; Index < CandidateScores.Num(); ++Index)
		{
			if (CandidateScores[Index] > BestScore)
			{
				BestScore = CandidateScores[Index];
				BestIndex = Index;
				BestCount = 1;
			}
			else if (CandidateScores[Index] == BestScore)
			{
				++BestCount;
			}
		}
		if (BestIndex != INDEX_NONE && BestCount == 1)
		{
			ResolvedMaterialPath = CandidateAssets[BestIndex].GetObjectPathString();
			Material = LoadObject<UMaterialInterface>(nullptr, *ResolvedMaterialPath);
		}
		else if (BestCount > 1)
		{
			TSharedPtr<FJsonObject> Data = MakeShared<FJsonObject>();
			TArray<TSharedPtr<FJsonValue>> Names;
			for (int32 Index = 0; Index < CandidateScores.Num(); ++Index)
			{
				if (CandidateScores[Index] == BestScore)
				{
					Names.Add(MakeShared<FJsonValueString>(
						CandidateAssets[Index].GetObjectPathString()));
				}
			}
			Data->SetArrayField(TEXT("candidates"), Names);
			return MakeErrorWithCode(TEXT("AMBIGUOUS_MATERIAL"),
				FString::Printf(TEXT("Multiple materials match '%s'; pass an exact material path"), *MaterialPath), Data);
		}
	}
	if (!Material)
	{
		return MakeErrorWithCode(TEXT("ASSET_NOT_FOUND"),
			FString::Printf(TEXT("Material not found: %s"), *MaterialPath));
	}

	UWorld* World = GEditor->GetEditorWorldContext().World();
	if (!World)
	{
		return MakeErrorWithCode(TEXT("NO_EDITOR_WORLD"), TEXT("No editor world is open"));
	}

	// World Partition 关卡的外部 Actor 默认不会全部载入；先同步载入以便按标签定位。
	// 引用数组保留到函数结束，避免赋值后、保存前被卸载。
	TArray<FWorldPartitionReference> LoadedActorRefs;
	if (UWorldPartition* WorldPartition = World->GetWorldPartition())
	{
		if (UActorDescContainer* ActorDescContainer = WorldPartition->GetActorDescContainer())
		{
			ActorDescContainer->LoadAllActors(LoadedActorRefs);
		}
	}

	// 在所有已加载关卡（含流式子关卡）中收集 Actor。World Partition 的外部 Actor
	// 会位于各自的包中，因此对象名也要参与匹配。
	TArray<AActor*> AllActors;
	for (ULevel* Level : World->GetLevels())
	{
		if (!Level)
		{
			continue;
		}
		for (AActor* Actor : Level->Actors)
		{
			if (Actor && !AllActors.Contains(Actor))
			{
				AllActors.Add(Actor);
			}
		}
	}

	AActor* TargetActor = nullptr;
	TArray<AActor*> PartialMatches;
	TArray<FString> CandidateLabels;
	for (AActor* Actor : AllActors)
	{
		const FString Label = Actor->GetActorLabel();
		const FString Name = Actor->GetName();
		if (!Label.IsEmpty())
		{
			CandidateLabels.AddUnique(Label);
		}
		if (Label == ActorLabel || Name == ActorLabel)
		{
			TargetActor = Actor;
			break;
		}
		if (Label.Contains(ActorLabel, ESearchCase::IgnoreCase) ||
			Name.Contains(ActorLabel, ESearchCase::IgnoreCase))
		{
			PartialMatches.AddUnique(Actor);
		}
	}
	if (!TargetActor && PartialMatches.Num() == 1)
	{
		TargetActor = PartialMatches[0];
	}
	if (!TargetActor)
	{
		TSharedPtr<FJsonObject> Data = MakeShared<FJsonObject>();
		TArray<TSharedPtr<FJsonValue>> Candidates;
		for (const FString& Label : CandidateLabels)
		{
			Candidates.Add(MakeShared<FJsonValueString>(Label));
		}
		Data->SetArrayField(TEXT("candidate_labels"), Candidates);
		if (PartialMatches.Num() > 1)
		{
			return MakeErrorWithCode(TEXT("AMBIGUOUS_ACTOR"),
				FString::Printf(TEXT("Multiple actors match '%s'; pass an exact Actor label"), *ActorLabel), Data);
		}
		return MakeErrorWithCode(TEXT("ACTOR_NOT_FOUND"),
			FString::Printf(TEXT("No loaded actor matches '%s' in the current level"), *ActorLabel), Data);
	}

	// World Partition 外部 Actor 的 Outermost 是外部包，关卡包要从 ActorLevel 取。
	ULevel* ActorLevel = TargetActor->GetLevel();
	UPackage* Package = ActorLevel ? ActorLevel->GetOutermost() : TargetActor->GetOutermost();
	FString PackageName = Package ? Package->GetName() : FString();
	if (!PackageName.StartsWith(TEXT("/")))
	{
		PackageName = Package ? Package->GetPathName() : FString();
	}
	if (!Package || !PackageName.StartsWith(TEXT("/Game/")) || !Package->ContainsMap())
	{
		return MakeErrorWithCode(TEXT("LEVEL_OUTSIDE_CONTENT"),
			FString::Printf(TEXT("Actor's level package %s is not a project map under /Game"), *PackageName));
	}
	FString MapFilename;
	if (!FPackageName::TryConvertLongPackageNameToFilename(PackageName, MapFilename, FPackageName::GetMapPackageExtension()))
	{
		return MakeErrorWithCode(TEXT("LEVEL_OUTSIDE_CONTENT"),
			FString::Printf(TEXT("Cannot resolve a .umap path for %s"), *PackageName));
	}
	const FString FullMapFilename = FPaths::ConvertRelativePathToFull(MapFilename);
	const FString ContentDir = FPaths::ConvertRelativePathToFull(FPaths::ProjectContentDir());
	if (!FPaths::IsUnderDirectory(FullMapFilename, ContentDir))
	{
		return MakeErrorWithCode(TEXT("LEVEL_OUTSIDE_CONTENT"),
			FString::Printf(TEXT("Refusing to write a map outside the project Content directory: %s"), *FullMapFilename));
	}

	TArray<UMeshComponent*> MeshComponents;
	TargetActor->GetComponents<UMeshComponent>(MeshComponents);
	if (MeshComponents.Num() == 0)
	{
		return MakeErrorWithCode(TEXT("NO_MESH_COMPONENT"),
			FString::Printf(TEXT("Actor '%s' has no mesh component to receive a material"), *ActorLabel));
	}

	TargetActor->Modify();
	for (UMeshComponent* Component : MeshComponents)
	{
		if (!Component)
		{
			continue;
		}
		Component->Modify();
		Component->SetMaterial(SlotIndex, Material);
	}
	Package->MarkPackageDirty();
	UPackage* ActorPackage = TargetActor->GetOutermost();
	if (ActorPackage && ActorPackage != Package)
	{
		ActorPackage->MarkPackageDirty();
	}

	bool bSaved = false;
	if (bSaveLevel)
	{
		TArray<UPackage*> PackagesToSave{Package};
		if (ActorPackage && ActorPackage != Package)
		{
			PackagesToSave.Add(ActorPackage);
		}
		const FEditorFileUtils::EPromptReturnCode SaveCode =
			FEditorFileUtils::PromptForCheckoutAndSave(PackagesToSave, /*bCheckDirty=*/false, /*bPromptToSave=*/false);
		bSaved = SaveCode == FEditorFileUtils::PR_Success && IFileManager::Get().FileExists(*FullMapFilename);
		if (!bSaved)
		{
			TSharedPtr<FJsonObject> Data = MakeShared<FJsonObject>();
			Data->SetStringField(TEXT("actor_label"), TargetActor->GetActorLabel());
			Data->SetStringField(TEXT("material_path"), Material->GetPathName());
			Data->SetNumberField(TEXT("slot_index"), SlotIndex);
			Data->SetNumberField(TEXT("components_updated"), MeshComponents.Num());
			Data->SetBoolField(TEXT("level_saved"), false);
			return MakeErrorWithCode(TEXT("SAVE_FAILED"),
				TEXT("Material was assigned in memory, but saving the map failed"), Data);
		}
	}

	TSharedPtr<FJsonObject> Data = MakeShared<FJsonObject>();
	Data->SetStringField(TEXT("actor_label"), TargetActor->GetActorLabel());
	Data->SetStringField(TEXT("actor_class"), TargetActor->GetClass()->GetPathName());
	Data->SetStringField(TEXT("requested_material_path"), MaterialPath);
	Data->SetStringField(TEXT("material_path"), Material->GetPathName());
	Data->SetStringField(TEXT("resolved_material_path"), ResolvedMaterialPath);
	Data->SetNumberField(TEXT("slot_index"), SlotIndex);
	Data->SetNumberField(TEXT("components_updated"), MeshComponents.Num());
	Data->SetStringField(TEXT("package"), PackageName);
	Data->SetStringField(TEXT("map_file"), FullMapFilename);
	Data->SetBoolField(TEXT("level_saved"), bSaved);
	return MakeSuccess(Data, FString::Printf(TEXT("Assigned %s to '%s' slot %d"),
		*Material->GetName(), *ActorLabel, SlotIndex));
}

FAIToolResponse FAISafeProductionTools::SaveAsset(const TSharedPtr<FJsonObject>& Params)
{
	using namespace AIUEBridgeHelpers;

	FString Error;
	if (!ValidateEditorContext(Error))
	{
		return MakeErrorWithCode(TEXT("PROJECT_NOT_LOADED"), Error);
	}

	const FString AssetPath = GetJsonStringField(Params, TEXT("asset_path"));
	if (AssetPath.IsEmpty())
	{
		return MakeErrorWithCode(TEXT("VALIDATION_ERROR"), TEXT("asset_path is required"));
	}

	// 归一化：对象路径 -> 包名（去掉 .ObjectName 后缀）
	FString PackageName = AssetPath;
	int32 DotIndex = INDEX_NONE;
	if (PackageName.FindChar(TEXT('.'), DotIndex))
	{
		PackageName.LeftInline(DotIndex);
	}

	if (!ValidateContentPackagePath(PackageName, Error))
	{
		return MakeErrorWithCode(TEXT("PATH_OUTSIDE_CONTENT"), Error);
	}

	FString SaveError;
	if (!SavePackageForAsset(PackageName, SaveError))
	{
		return MakeErrorWithCode(TEXT("ASSET_NOT_FOUND"), SaveError);
	}

	TSharedPtr<FJsonObject> Data = MakeShared<FJsonObject>();
	Data->SetStringField(TEXT("package_path"), PackageName);
	Data->SetStringField(TEXT("asset_file"),
		FPackageName::LongPackageNameToFilename(PackageName, FPackageName::GetAssetPackageExtension()));
	return MakeSuccess(Data, FString::Printf(TEXT("Package saved: %s"), *PackageName));
}

FAIToolResponse FAISafeProductionTools::CaptureEditorScreenshot(const TSharedPtr<FJsonObject>& Params)
{
	using namespace AIUEBridgeHelpers;

	FString Error;
	if (!ValidateEditorContext(Error))
	{
		return MakeErrorWithCode(TEXT("PROJECT_NOT_LOADED"), Error);
	}

	FViewport* Viewport = GEditor->GetActiveViewport();
	if (!Viewport)
	{
		return MakeErrorWithCode(TEXT("NO_ACTIVE_VIEWPORT"), TEXT("No active editor viewport"));
	}

	FString BaseName = GetJsonStringField(Params, TEXT("filename"));
	if (BaseName.IsEmpty())
	{
		BaseName = FString::Printf(TEXT("screenshot_%s"), *FDateTime::Now().ToString(TEXT("%Y%m%d_%H%M%S")));
	}
	// 只允许文件名主体，防止路径穿越
	BaseName = FPaths::GetBaseFilename(BaseName);
	BaseName.ReplaceInline(TEXT(" "), TEXT("_"));
	for (int32 i = BaseName.Len() - 1; i >= 0; --i)
	{
		const TCHAR C = BaseName[i];
		if (!FChar::IsAlnum(C) && C != TEXT('_') && C != TEXT('-'))
		{
			BaseName.RemoveAt(i);
		}
	}
	if (BaseName.IsEmpty())
	{
		BaseName = TEXT("screenshot");
	}

	const FString Dir = FPaths::ProjectSavedDir() / TEXT("AIUEBridge") / TEXT("Screenshots");
	if (!IFileManager::Get().MakeDirectory(*Dir, true))
	{
		return MakeErrorWithCode(TEXT("SCREENSHOT_FAILED"),
			FString::Printf(TEXT("Failed to create screenshot directory: %s"), *Dir));
	}
	const FString FullPath = Dir / BaseName + TEXT(".png");

	FlushRenderingCommands();
	const FIntPoint SizeXY = Viewport->GetSizeXY();
	if (SizeXY.X <= 0 || SizeXY.Y <= 0)
	{
		return MakeErrorWithCode(TEXT("SCREENSHOT_FAILED"), TEXT("Viewport has invalid size"));
	}

	TArray<FColor> Bitmap;
	if (!Viewport->ReadPixels(Bitmap, FReadSurfaceDataFlags(), FIntRect(0, 0, SizeXY.X, SizeXY.Y)) || Bitmap.Num() == 0)
	{
		return MakeErrorWithCode(TEXT("SCREENSHOT_FAILED"), TEXT("Viewport ReadPixels failed"));
	}

	TArray64<uint8> PngData;
	FImageUtils::PNGCompressImageArray(
		SizeXY.X, SizeXY.Y,
		TArrayView64<const FColor>(Bitmap.GetData(), Bitmap.Num()),
		PngData);
	if (PngData.Num() == 0 ||
		!FFileHelper::SaveArrayToFile(TArrayView<const uint8>(PngData.GetData(), static_cast<int32>(PngData.Num())), *FullPath))
	{
		return MakeErrorWithCode(TEXT("SCREENSHOT_FAILED"),
			FString::Printf(TEXT("Failed to write screenshot: %s"), *FullPath));
	}

	TSharedPtr<FJsonObject> Data = MakeShared<FJsonObject>();
	Data->SetStringField(TEXT("file_path"), FullPath);
	Data->SetNumberField(TEXT("width"), SizeXY.X);
	Data->SetNumberField(TEXT("height"), SizeXY.Y);
	return MakeSuccess(Data, FString::Printf(TEXT("Screenshot saved: %s"), *FullPath));
}
