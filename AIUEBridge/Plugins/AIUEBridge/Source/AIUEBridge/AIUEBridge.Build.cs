using UnrealBuildTool;

public class AIUEBridge : ModuleRules
{
	public AIUEBridge(ReadOnlyTargetRules Target) : base(Target)
	{
		PCHUsage = PCHUsageMode.UseExplicitOrSharedPCHs;

		PublicDependencyModuleNames.AddRange(
			new string[]
			{
				"Core",
				"CoreUObject",
				"DeveloperSettings",
				"Engine",
				"Json",
				"JsonUtilities",
			}
		);

		PrivateDependencyModuleNames.AddRange(
			new string[]
			{
				"AssetRegistry",
				"AssetTools",
				"BlueprintGraph",
				"EditorSubsystem",
				"EnhancedInput",
				"EngineSettings",
				"GameplayTags",
				"HTTP",
				"HTTPServer",
				"InputCore",
				"Kismet",
				"KismetCompiler",
				"Projects",
				"RenderCore",
				"ToolMenus",
				"UMG",
				"UMGEditor",
				"UnrealEd",
			}
		);
	}
}
