using UnrealBuildTool;
using System.Collections.Generic;

public class AIUEBridgeTestEditorTarget : TargetRules
{
	public AIUEBridgeTestEditorTarget(TargetInfo Target) : base(Target)
	{
		Type = TargetType.Editor;
		// Latest 让构建设置与包含顺序随当前引擎版本自适应（UE 5.4+ 起共享引擎构建产物要求设置一致）。
		DefaultBuildSettings = BuildSettingsVersion.Latest;
		IncludeOrderVersion = EngineIncludeOrderVersion.Latest;
		ExtraModuleNames.Add("AIUEBridgeTest");
	}
}
