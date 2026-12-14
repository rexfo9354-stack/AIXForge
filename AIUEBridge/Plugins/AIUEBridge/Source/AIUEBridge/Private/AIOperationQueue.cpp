#include "AIOperationQueue.h"

#include "AIUEBridge.h"
#include "AIToolRegistry.h"

FAIOperationQueue& FAIOperationQueue::Get()
{
	static FAIOperationQueue Instance;
	return Instance;
}

void FAIOperationQueue::Start()
{
	if (bAccepting)
	{
		return;
	}

	if (!TickerHandle.IsValid())
	{
		TickerHandle = FTSTicker::GetCoreTicker().AddTicker(
			FTickerDelegate::CreateRaw(this, &FAIOperationQueue::Tick));
	}
	bAccepting = true;

	UE_LOG(LogAIUEBridge, Log, TEXT("AIUEBridge operation queue started (max pending: %d, current pending: %d)"), MaxPendingCommands, PendingCount.GetValue());
}

void FAIOperationQueue::Shutdown()
{
	bAccepting = false;

	if (TickerHandle.IsValid())
	{
		FTSTicker::GetCoreTicker().RemoveTicker(TickerHandle);
		TickerHandle.Reset();
	}

	// 取消仍在排队的命令，等待方会因终态而返回，不会挂死。
	FQueuedCommand Command;
	while (Pending.Dequeue(Command))
	{
		PendingCount.Decrement();
		FScopeLock Lock(&RecordsMutex);
		if (TSharedPtr<FOperationRecord>* Found = Records.Find(Command.OperationId))
		{
			FOperationRecord& Record = **Found;
			if (Record.Status == EOperationStatus::Queued)
			{
				Record.Status = EOperationStatus::Failed;
				Record.bSuccess = false;
				Record.ErrorCode = TEXT("OPERATION_CANCELLED");
				Record.Message = TEXT("Operation cancelled: editor shutting down");
				Record.FinishedAtSeconds = FPlatformTime::Seconds();
			}
		}
	}

	UE_LOG(LogAIUEBridge, Log, TEXT("AIUEBridge operation queue stopped"));
}

bool FAIOperationQueue::IsAccepting() const
{
	return bAccepting;
}

int32 FAIOperationQueue::GetPendingCount() const
{
	return PendingCount.GetValue();
}

FString FAIOperationQueue::Enqueue(const FString& ToolName, const TSharedPtr<FJsonObject>& Params)
{
	if (!bAccepting)
	{
		return FString();
	}
	if (PendingCount.GetValue() >= MaxPendingCommands)
	{
		return FString();
	}

	FQueuedCommand Command;
	const FString OperationId = FGuid::NewGuid().ToString(EGuidFormats::DigitsWithHyphensLower);
	Command.OperationId = OperationId;
	Command.ToolName = ToolName;
	Command.Params = Params;

	{
		FScopeLock Lock(&RecordsMutex);
		TSharedPtr<FOperationRecord> Record = MakeShared<FOperationRecord>();
		Record->OperationId = Command.OperationId;
		Record->ToolName = ToolName;
		Record->CreatedAtSeconds = FPlatformTime::Seconds();
		Records.Add(Command.OperationId, Record);
		PruneRecords();
	}

	Pending.Enqueue(MoveTemp(Command));
	PendingCount.Increment();

	return OperationId;
}

void FAIOperationQueue::PumpOnGameThread()
{
	if (!IsInGameThread())
	{
		return;
	}

	// HTTP 回调本身就可能运行在 GameThread；此时同步等待会让 Ticker 无法执行，形成自锁。
	// 因此先就地按序消费已入队命令（仍在 GameThread 上执行工具）。
	for (int32 Guard = 0; Guard < MaxPendingCommands && PendingCount.GetValue() > 0; ++Guard)
	{
		Tick(0.0f);
	}
}

bool FAIOperationQueue::WaitForCompletion(const FString& OperationId, double TimeoutSeconds) const
{
	const double Deadline = FPlatformTime::Seconds() + TimeoutSeconds;
	while (FPlatformTime::Seconds() < Deadline)
	{
		{
			FScopeLock Lock(&RecordsMutex);
			if (const TSharedPtr<FOperationRecord>* Found = Records.Find(OperationId))
			{
				const EOperationStatus Status = (*Found)->Status;
				if (Status == EOperationStatus::Succeeded || Status == EOperationStatus::Failed)
				{
					return true;
				}
			}
		}
		FPlatformProcess::Sleep(0.01f);
	}
	return false;
}

TSharedPtr<FJsonObject> FAIOperationQueue::GetOperationJson(const FString& OperationId) const
{
	FScopeLock Lock(&RecordsMutex);
	const TSharedPtr<FOperationRecord>* Found = Records.Find(OperationId);
	if (!Found || !Found->IsValid())
	{
		return nullptr;
	}

	const FOperationRecord& Record = **Found;
	TSharedPtr<FJsonObject> Json = MakeShared<FJsonObject>();
	Json->SetStringField(TEXT("operation_id"), Record.OperationId);
	Json->SetStringField(TEXT("tool"), Record.ToolName);
	Json->SetStringField(TEXT("status"), StatusToString(Record.Status));
	Json->SetNumberField(TEXT("created_at"), Record.CreatedAtSeconds);

	if (Record.Status == EOperationStatus::Running || Record.Status == EOperationStatus::Succeeded
		|| Record.Status == EOperationStatus::Failed)
	{
		Json->SetNumberField(TEXT("started_at"), Record.StartedAtSeconds);
	}
	if (Record.Status == EOperationStatus::Succeeded || Record.Status == EOperationStatus::Failed)
	{
		Json->SetBoolField(TEXT("success"), Record.bSuccess);
		Json->SetNumberField(TEXT("finished_at"), Record.FinishedAtSeconds);
		Json->SetNumberField(
			TEXT("duration_ms"),
			(Record.FinishedAtSeconds - Record.StartedAtSeconds) * 1000.0);
		if (!Record.Message.IsEmpty())
		{
			Json->SetStringField(TEXT("message"), Record.Message);
		}
		if (!Record.ErrorCode.IsEmpty())
		{
			Json->SetStringField(TEXT("error_code"), Record.ErrorCode);
		}
		if (Record.Data.IsValid())
		{
			Json->SetObjectField(TEXT("data"), Record.Data);
		}
	}
	return Json;
}

bool FAIOperationQueue::Tick(float DeltaTime)
{
	FQueuedCommand Command;
	if (!Pending.Dequeue(Command))
	{
		return true;
	}
	PendingCount.Decrement();

	TSharedPtr<FOperationRecord> Record;
	{
		FScopeLock Lock(&RecordsMutex);
		if (TSharedPtr<FOperationRecord>* Found = Records.Find(Command.OperationId))
		{
			Record = *Found;
		}
	}
	if (!Record.IsValid())
	{
		return true;
	}

	Record->Status = EOperationStatus::Running;
	Record->StartedAtSeconds = FPlatformTime::Seconds();

	if (!IsInGameThread())
	{
		// 防御：FTSTicker 回调应位于 GameThread；若不在则拒绝执行并记录，禁止跨线程操作 UObject。
		Record->Status = EOperationStatus::Failed;
		Record->bSuccess = false;
		Record->ErrorCode = TEXT("THREAD_VIOLATION");
		Record->Message = TEXT("Operation queue tick is not on game thread");
		Record->FinishedAtSeconds = FPlatformTime::Seconds();
		UE_LOG(LogAIUEBridge, Error, TEXT("Operation %s aborted: tick not on game thread"), *Record->OperationId);
		return true;
	}

	const FAIToolResponse Response = FAIToolRegistry::Get().ExecuteTool(Command.ToolName, Command.Params);
	CompleteRecord(Record, Response);
	return true;
}

void FAIOperationQueue::CompleteRecord(const TSharedPtr<FOperationRecord>& Record, const FAIToolResponse& Response)
{
	FScopeLock Lock(&RecordsMutex);
	Record->bSuccess = Response.bSuccess;
	Record->Message = Response.Message;
	Record->ErrorCode = Response.ErrorCode;
	if (!Record->bSuccess && Record->ErrorCode.IsEmpty())
	{
		Record->ErrorCode = TEXT("UE_TOOL_FAILED");
	}
	Record->Data = Response.Data;
	Record->Status = Response.bSuccess ? EOperationStatus::Succeeded : EOperationStatus::Failed;
	Record->FinishedAtSeconds = FPlatformTime::Seconds();
}

void FAIOperationQueue::PruneRecords()
{
	// 调用方已持有 RecordsMutex。仅修剪已到终态的记录。
	if (Records.Num() <= MaxRecords)
	{
		return;
	}

	TArray<FString> FinishedIds;
	for (const TPair<FString, TSharedPtr<FOperationRecord>>& Pair : Records)
	{
		if (Pair.Value->Status == EOperationStatus::Succeeded || Pair.Value->Status == EOperationStatus::Failed)
		{
			FinishedIds.Add(Pair.Key);
		}
	}

	// 按完成时间从旧到新删除，直到低于上限。
	FinishedIds.Sort([this](const FString& A, const FString& B)
	{
		return Records[A]->FinishedAtSeconds < Records[B]->FinishedAtSeconds;
	});

	int32 ToRemove = Records.Num() - MaxRecords;
	for (const FString& Id : FinishedIds)
	{
		if (ToRemove <= 0)
		{
			break;
		}
		Records.Remove(Id);
		--ToRemove;
	}
}

const TCHAR* FAIOperationQueue::StatusToString(EOperationStatus Status)
{
	switch (Status)
	{
	case EOperationStatus::Queued: return TEXT("QUEUED");
	case EOperationStatus::Running: return TEXT("RUNNING");
	case EOperationStatus::Succeeded: return TEXT("SUCCEEDED");
	case EOperationStatus::Failed: return TEXT("FAILED");
	default: return TEXT("UNKNOWN");
	}
}
