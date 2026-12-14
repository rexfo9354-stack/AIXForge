#include "AIMCPBridge.h"

#include "AIOperationQueue.h"
#include "AIUEBridge.h"
#include "AIUEBridgeHelpers.h"
#include "AIToolRegistry.h"
#include "HAL/ThreadSafeBool.h"
#include "HttpPath.h"
#include "HttpServerModule.h"
#include "HttpServerRequest.h"
#include "HttpServerResponse.h"
#include "IHttpRouter.h"
#include "Misc/App.h"
#include "Misc/EngineVersion.h"

#include <atomic>

namespace
{
	/** UE 5.5 起 FHttpRequestHandler 由 TFunction 改为 TDelegate（只能经 CreateLambda 构造），
	 *  UE 5.3/5.4 仍为 TFunction（可直接由 lambda 构造）。用重载探测避免写死引擎版本。 */
	template <typename FunctorType>
	auto MakeHttpHandlerImpl(FunctorType&& Functor, int)
		-> decltype(FHttpRequestHandler::CreateLambda(Forward<FunctorType>(Functor)))
	{
		return FHttpRequestHandler::CreateLambda(Forward<FunctorType>(Functor));
	}

	template <typename FunctorType>
	FHttpRequestHandler MakeHttpHandlerImpl(FunctorType&& Functor, ...)
	{
		return FHttpRequestHandler(Forward<FunctorType>(Functor));
	}

	template <typename FunctorType>
	FHttpRequestHandler MakeHttpHandler(FunctorType&& Functor)
	{
		return MakeHttpHandlerImpl(Forward<FunctorType>(Functor), 0);
	}
}

void FAIMCPBridge::Start(const int32 Port)
{
	if (bIsRunning)
	{
		return;
	}

	ServerPort = Port;
	FHttpServerModule& HttpServerModule = FHttpServerModule::Get();
	TSharedPtr<IHttpRouter> Router = HttpServerModule.GetHttpRouter(Port);

	if (!Router.IsValid())
	{
		UE_LOG(LogAIUEBridge, Error, TEXT("Failed to get HTTP router on port %d"), Port);
		return;
	}

	Router->BindRoute(
		FHttpPath(TEXT("/api/health")),
		EHttpServerRequestVerbs::VERB_GET,
		MakeHttpHandler([this](const FHttpServerRequest& Request, const FHttpResultCallback& OnComplete)
		{
			return HandleHealth(Request, OnComplete);
		}));

	Router->BindRoute(
		FHttpPath(TEXT("/api/tools")),
		EHttpServerRequestVerbs::VERB_GET,
		MakeHttpHandler([this](const FHttpServerRequest& Request, const FHttpResultCallback& OnComplete)
		{
			return HandleListTools(Request, OnComplete);
		}));

	Router->BindRoute(
		FHttpPath(TEXT("/api/tool/execute")),
		EHttpServerRequestVerbs::VERB_POST,
		MakeHttpHandler([this](const FHttpServerRequest& Request, const FHttpResultCallback& OnComplete)
		{
			return HandleExecuteTool(Request, OnComplete);
		}));

	// PHASE 04 — operation 状态查询（查询参数形式，兼容性好）
	Router->BindRoute(
		FHttpPath(TEXT("/api/operation")),
		EHttpServerRequestVerbs::VERB_GET,
		MakeHttpHandler([this](const FHttpServerRequest& Request, const FHttpResultCallback& OnComplete)
		{
			return HandleGetOperation(Request, OnComplete);
		}));

	// PHASE 04 — operation 状态查询（路径参数形式；若路由参数不可用则降级到查询参数）
	Router->BindRoute(
		FHttpPath(TEXT("/api/operation/:operationId")),
		EHttpServerRequestVerbs::VERB_GET,
		MakeHttpHandler([this](const FHttpServerRequest& Request, const FHttpResultCallback& OnComplete)
		{
			return HandleGetOperation(Request, OnComplete);
		}));

	HttpServerModule.StartAllListeners();
	bIsRunning = true;

	UE_LOG(LogAIUEBridge, Log, TEXT("AIUEBridge MCP server started on port %d"), Port);
}

void FAIMCPBridge::Stop()
{
	if (!bIsRunning)
	{
		return;
	}

	FHttpServerModule& HttpServerModule = FHttpServerModule::Get();
	HttpServerModule.StopAllListeners();
	bIsRunning = false;

	UE_LOG(LogAIUEBridge, Log, TEXT("AIUEBridge MCP server stopped"));
}

bool FAIMCPBridge::HandleHealth(const FHttpServerRequest& Request, const FHttpResultCallback& OnComplete)
{
	TSharedPtr<FJsonObject> Body = MakeShared<FJsonObject>();
	Body->SetStringField(TEXT("status"), TEXT("ok"));
	Body->SetStringField(TEXT("service"), TEXT("AIUEBridge"));
	Body->SetNumberField(TEXT("port"), ServerPort);
	// PHASE 04 — 追加字段（旧字段不变）
	Body->SetStringField(TEXT("engine_version"), FEngineVersion::Current().ToString());
	Body->SetStringField(TEXT("project_name"), FApp::GetProjectName());
	Body->SetBoolField(TEXT("queue_accepting"), FAIOperationQueue::Get().IsAccepting());
	OnComplete(MakeJsonResponse(Body));
	return true;
}

bool FAIMCPBridge::HandleListTools(const FHttpServerRequest& Request, const FHttpResultCallback& OnComplete)
{
	const TSharedPtr<FJsonObject> Tools = FAIToolRegistry::Get().ListTools();
	OnComplete(MakeJsonResponse(Tools));
	return true;
}

bool FAIMCPBridge::HandleExecuteTool(const FHttpServerRequest& Request, const FHttpResultCallback& OnComplete)
{
	// PHASE 04 — 一次性记录回调线程，验证“HTTP 接收与 Editor 执行分离”（期望非 GameThread）
	static std::atomic<bool> bLoggedCallbackThread{false};
	if (!bLoggedCallbackThread.exchange(true))
	{
		UE_LOG(
			LogAIUEBridge,
			Log,
			TEXT("HandleExecuteTool callback thread check: IsInGameThread=%d (execution is dispatched to the game-thread command queue)"),
			IsInGameThread() ? 1 : 0);
	}

	const FString BodyString = RequestBodyToString(Request);
	const TSharedPtr<FJsonObject> RequestJson = AIUEBridgeHelpers::ParseJsonObject(BodyString);

	if (!RequestJson.IsValid())
	{
		TSharedPtr<FJsonObject> ErrorBody = MakeShared<FJsonObject>();
		ErrorBody->SetBoolField(TEXT("success"), false);
		ErrorBody->SetStringField(TEXT("message"), TEXT("Invalid JSON body"));
		OnComplete(MakeJsonResponse(ErrorBody, EHttpServerResponseCodes::BadRequest));
		return true;
	}

	FString ToolName;
	if (!RequestJson->TryGetStringField(TEXT("tool"), ToolName) || ToolName.IsEmpty())
	{
		TSharedPtr<FJsonObject> ErrorBody = MakeShared<FJsonObject>();
		ErrorBody->SetBoolField(TEXT("success"), false);
		ErrorBody->SetStringField(TEXT("message"), TEXT("Missing required field: tool"));
		OnComplete(MakeJsonResponse(ErrorBody, EHttpServerResponseCodes::BadRequest));
		return true;
	}

	TSharedPtr<FJsonObject> Params;
	const TSharedPtr<FJsonObject>* ParamsPtr = nullptr;
	if (RequestJson->TryGetObjectField(TEXT("params"), ParamsPtr) && ParamsPtr && ParamsPtr->IsValid())
	{
		Params = *ParamsPtr;
	}
	else
	{
		Params = MakeShared<FJsonObject>();
	}

	// PHASE 04 — 投递到主线程命令队列，HTTP 线程不直接执行工具
	FAIOperationQueue& Queue = FAIOperationQueue::Get();
	if (!Queue.IsAccepting())
	{
		TSharedPtr<FJsonObject> ErrorBody = MakeShared<FJsonObject>();
		ErrorBody->SetBoolField(TEXT("success"), false);
		ErrorBody->SetStringField(TEXT("message"), TEXT("Editor is shutting down; the operation queue is not accepting commands"));
		ErrorBody->SetStringField(TEXT("error_code"), TEXT("EDITOR_SHUTTING_DOWN"));
		OnComplete(MakeJsonResponse(ErrorBody, EHttpServerResponseCodes::ServiceUnavail));
		return true;
	}

	const FString OperationId = Queue.Enqueue(ToolName, Params);
	if (OperationId.IsEmpty())
	{
		UE_LOG(LogAIUEBridge, Warning, TEXT("Execute rejected: accepting=%d pending=%d max=%d tool=%s"),
			Queue.IsAccepting() ? 1 : 0, Queue.GetPendingCount(), FAIOperationQueue::MaxPendingCommands, *ToolName);
		TSharedPtr<FJsonObject> ErrorBody = MakeShared<FJsonObject>();
		ErrorBody->SetBoolField(TEXT("success"), false);
		ErrorBody->SetStringField(
			TEXT("message"),
			FString::Printf(TEXT("Operation queue is full (max %d pending commands); retry later"), FAIOperationQueue::MaxPendingCommands));
		ErrorBody->SetStringField(TEXT("error_code"), TEXT("RESOURCE_BUSY"));
		OnComplete(MakeJsonResponse(ErrorBody, static_cast<EHttpServerResponseCodes>(429)));
		return true;
	}

	// 同步兼容路径：有界等待完成。HTTP 200 不代表执行成功，以 success/error_code 为准。
	// HTTP 回调可能运行在 GameThread，先就地消费队列，避免等待期间 Ticker 无法推进而超时。
	Queue.PumpOnGameThread();
	if (!Queue.WaitForCompletion(OperationId, FAIOperationQueue::SyncWaitTimeoutSeconds))
	{
		TSharedPtr<FJsonObject> TimeoutBody = MakeShared<FJsonObject>();
		TimeoutBody->SetBoolField(TEXT("success"), false);
		TimeoutBody->SetStringField(
			TEXT("message"),
			TEXT("Execution outcome unknown: timed out waiting for completion; poll GET /api/operation/{id}"));
		TimeoutBody->SetStringField(TEXT("error_code"), TEXT("UNKNOWN_EXECUTION_OUTCOME"));
		TimeoutBody->SetStringField(TEXT("operation_id"), OperationId);
		OnComplete(MakeJsonResponse(TimeoutBody, EHttpServerResponseCodes::Ok));
		return true;
	}

	TSharedPtr<FJsonObject> OperationJson = Queue.GetOperationJson(OperationId);
	if (!OperationJson.IsValid())
	{
		// 终态后被裁剪的极端情况：同样按未知结果处理
		TSharedPtr<FJsonObject> UnknownBody = MakeShared<FJsonObject>();
		UnknownBody->SetBoolField(TEXT("success"), false);
		UnknownBody->SetStringField(
			TEXT("message"),
			TEXT("Execution outcome unknown: operation record unavailable; poll GET /api/operation/{id}"));
		UnknownBody->SetStringField(TEXT("error_code"), TEXT("UNKNOWN_EXECUTION_OUTCOME"));
		UnknownBody->SetStringField(TEXT("operation_id"), OperationId);
		OnComplete(MakeJsonResponse(UnknownBody, EHttpServerResponseCodes::Ok));
		return true;
	}

	// 兼容旧响应结构：success/message/data 保持顶层，追加 operation_id/duration_ms/error_code
	bool bSuccess = false;
	OperationJson->TryGetBoolField(TEXT("success"), bSuccess);

	TSharedPtr<FJsonObject> Body = MakeShared<FJsonObject>();
	Body->SetBoolField(TEXT("success"), bSuccess);

	FString Message;
	if (OperationJson->TryGetStringField(TEXT("message"), Message) && !Message.IsEmpty())
	{
		Body->SetStringField(TEXT("message"), Message);
	}

	const TSharedPtr<FJsonObject>* DataPtr = nullptr;
	if (OperationJson->TryGetObjectField(TEXT("data"), DataPtr) && DataPtr && DataPtr->IsValid())
	{
		Body->SetObjectField(TEXT("data"), *DataPtr);
	}

	FString ErrorCode;
	if (OperationJson->TryGetStringField(TEXT("error_code"), ErrorCode) && !ErrorCode.IsEmpty())
	{
		Body->SetStringField(TEXT("error_code"), ErrorCode);
	}

	Body->SetStringField(TEXT("operation_id"), OperationId);

	double DurationMs = 0.0;
	if (OperationJson->TryGetNumberField(TEXT("duration_ms"), DurationMs))
	{
		Body->SetNumberField(TEXT("duration_ms"), DurationMs);
	}

	const EHttpServerResponseCodes StatusCode = bSuccess
		? EHttpServerResponseCodes::Ok
		: EHttpServerResponseCodes::BadRequest;
	OnComplete(MakeJsonResponse(Body, StatusCode));
	return true;
}

bool FAIMCPBridge::HandleGetOperation(const FHttpServerRequest& Request, const FHttpResultCallback& OnComplete)
{
	FString OperationId;
	if (const FString* PathParam = Request.PathParams.Find(TEXT("operationId")))
	{
		OperationId = *PathParam;
	}
	else
	{
		if (Request.PathParams.Num() > 0)
		{
			UE_LOG(LogAIUEBridge, Warning, TEXT("HandleGetOperation: path param 'operationId' missing, falling back to query param 'id'"));
		}
		if (const FString* QueryParam = Request.QueryParams.Find(TEXT("id")))
		{
			OperationId = *QueryParam;
		}
	}

	if (OperationId.IsEmpty())
	{
		TSharedPtr<FJsonObject> ErrorBody = MakeShared<FJsonObject>();
		ErrorBody->SetBoolField(TEXT("success"), false);
		ErrorBody->SetStringField(TEXT("message"), TEXT("Missing required parameter: id (use /api/operation/{id} or /api/operation?id=...)"));
		OnComplete(MakeJsonResponse(ErrorBody, EHttpServerResponseCodes::BadRequest));
		return true;
	}

	const TSharedPtr<FJsonObject> OperationJson = FAIOperationQueue::Get().GetOperationJson(OperationId);
	if (!OperationJson.IsValid())
	{
		TSharedPtr<FJsonObject> ErrorBody = MakeShared<FJsonObject>();
		ErrorBody->SetBoolField(TEXT("success"), false);
		ErrorBody->SetStringField(TEXT("message"), FString::Printf(TEXT("Operation not found: %s"), *OperationId));
		ErrorBody->SetStringField(TEXT("error_code"), TEXT("OPERATION_NOT_FOUND"));
		OnComplete(MakeJsonResponse(ErrorBody, EHttpServerResponseCodes::NotFound));
		return true;
	}

	OnComplete(MakeJsonResponse(OperationJson));
	return true;
}

TUniquePtr<FHttpServerResponse> FAIMCPBridge::MakeJsonResponse(
	const TSharedPtr<FJsonObject>& JsonBody,
	const EHttpServerResponseCodes StatusCode) const
{
	TUniquePtr<FHttpServerResponse> Response = MakeUnique<FHttpServerResponse>();
	Response->Code = StatusCode;
	Response->Headers.Add(TEXT("Content-Type"), { TEXT("application/json") });

	const FString JsonString = AIUEBridgeHelpers::JsonObjectToString(JsonBody);
	FTCHARToUTF8 UTF8String(*JsonString);
	Response->Body.Append(reinterpret_cast<const uint8*>(UTF8String.Get()), UTF8String.Length());
	return Response;
}

FString FAIMCPBridge::RequestBodyToString(const FHttpServerRequest& Request) const
{
	if (Request.Body.Num() == 0)
	{
		return FString();
	}

	FUTF8ToTCHAR Convert(reinterpret_cast<const ANSICHAR*>(Request.Body.GetData()), Request.Body.Num());
	return FString(Convert.Length(), Convert.Get());
}
