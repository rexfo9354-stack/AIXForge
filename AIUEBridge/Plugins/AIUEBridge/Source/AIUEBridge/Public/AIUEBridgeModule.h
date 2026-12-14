#pragma once

#include "Modules/ModuleManager.h"

class FAIMCPBridge;

class FAIUEBridgeModule : public IModuleInterface
{
public:
	virtual void StartupModule() override;
	virtual void ShutdownModule() override;

private:
	TUniquePtr<FAIMCPBridge> MCPBridge;
};
