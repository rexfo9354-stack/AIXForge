#pragma once

#include "CoreMinimal.h"
#include "Engine/DeveloperSettings.h"
#include "AIUEBridgeSettings.generated.h"

UCLASS(Config = AIUEBridge, DefaultConfig, meta = (DisplayName = "AIUEBridge"))
class AIUEBRIDGE_API UAIUEBridgeSettings : public UDeveloperSettings
{
	GENERATED_BODY()

public:
	UAIUEBridgeSettings();

	UPROPERTY(Config, EditAnywhere, Category = "Server", meta = (ClampMin = "1024", ClampMax = "65535"))
	int32 MCPPort = 8765;

	UPROPERTY(Config, EditAnywhere, Category = "Server")
	bool bAutoStartServer = true;

	virtual FName GetCategoryName() const override;
};
