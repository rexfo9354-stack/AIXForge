#include "AIUEBridgeTypes.h"

TSharedPtr<FJsonObject> FAIToolResponse::ToJson() const
{
	TSharedPtr<FJsonObject> Result = MakeShared<FJsonObject>();
	Result->SetBoolField(TEXT("success"), bSuccess);

	if (!Message.IsEmpty())
	{
		Result->SetStringField(TEXT("message"), Message);
	}

	if (Data.IsValid())
	{
		Result->SetObjectField(TEXT("data"), Data);
	}

	if (!ErrorCode.IsEmpty())
	{
		Result->SetStringField(TEXT("error_code"), ErrorCode);
	}

	return Result;
}
