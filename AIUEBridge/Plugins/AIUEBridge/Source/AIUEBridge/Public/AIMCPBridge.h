#pragma once

#include "CoreMinimal.h"
#include "HttpServerRequest.h"
#include "HttpServerResponse.h"
#include "IHttpRouter.h"

class FAIMCPBridge
{
public:
	void Start(int32 Port = 8765);
	void Stop();

private:
	bool HandleListTools(const FHttpServerRequest& Request, const FHttpResultCallback& OnComplete);
	bool HandleExecuteTool(const FHttpServerRequest& Request, const FHttpResultCallback& OnComplete);
	bool HandleGetOperation(const FHttpServerRequest& Request, const FHttpResultCallback& OnComplete);
	bool HandleHealth(const FHttpServerRequest& Request, const FHttpResultCallback& OnComplete);

	TUniquePtr<FHttpServerResponse> MakeJsonResponse(const TSharedPtr<FJsonObject>& JsonBody, EHttpServerResponseCodes StatusCode = EHttpServerResponseCodes::Ok) const;
	FString RequestBodyToString(const FHttpServerRequest& Request) const;

	int32 ServerPort = 8765;
	bool bIsRunning = false;
};
