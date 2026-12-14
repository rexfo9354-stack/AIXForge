#include "AIUEBridgeModule.h"

#include "AIOperationQueue.h"
#include "AIUEBridge.h"
#include "AIUEBridgeSettings.h"
#include "AIMCPBridge.h"
#include "AIToolRegistry.h"
#include "HttpServerModule.h"
#include "Modules/ModuleManager.h"

#define LOCTEXT_NAMESPACE "FAIUEBridgeModule"

void FAIUEBridgeModule::StartupModule()
{
	if (!FModuleManager::Get().IsModuleLoaded(TEXT("HTTPServer")))
	{
		IModuleInterface* LoadedModule = FModuleManager::Get().LoadModule(TEXT("HTTPServer"));
		if (!LoadedModule)
		{
			UE_LOG(
				LogAIUEBridge,
				Error,
				TEXT("Failed to load HTTPServer runtime module. Ensure Engine/Source/Runtime/Online/HTTPServer exists in your UE install."));
		}
	}

	FAIToolRegistry::Get().RegisterAllTools();

	// PHASE 04 — 启动主线程命令队列（无论 HTTP 服务是否自启，队列都先就绪）
	FAIOperationQueue::Get().Start();

	const UAIUEBridgeSettings* Settings = GetDefault<UAIUEBridgeSettings>();
	if (Settings && Settings->bAutoStartServer)
	{
		MCPBridge = MakeUnique<FAIMCPBridge>();
		MCPBridge->Start(Settings->MCPPort);
		UE_LOG(LogAIUEBridge, Log, TEXT("AIUEBridge HTTP server started on port %d"), Settings->MCPPort);
	}
	else
	{
		UE_LOG(LogAIUEBridge, Warning, TEXT("AIUEBridge HTTP server disabled (bAutoStartServer=false)"));
	}

	UE_LOG(LogAIUEBridge, Log, TEXT("AIUEBridge execution layer initialized (UE 5.3+)"));
}

void FAIUEBridgeModule::ShutdownModule()
{
	// PHASE 04 — 先停队列（未执行的命令标记为 OPERATION_CANCELLED），再停 HTTP 服务
	FAIOperationQueue::Get().Shutdown();

	if (MCPBridge.IsValid())
	{
		MCPBridge->Stop();
		MCPBridge.Reset();
	}

	UE_LOG(LogAIUEBridge, Log, TEXT("AIUEBridge execution layer shutdown"));
}

#undef LOCTEXT_NAMESPACE

IMPLEMENT_MODULE(FAIUEBridgeModule, AIUEBridge)
