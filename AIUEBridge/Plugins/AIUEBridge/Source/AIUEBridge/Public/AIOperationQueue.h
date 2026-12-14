#pragma once

#include "CoreMinimal.h"
#include "AIUEBridgeTypes.h"
#include "Containers/Queue.h"
#include "Containers/Ticker.h"
#include "HAL/CriticalSection.h"
#include "HAL/ThreadSafeBool.h"
#include "HAL/ThreadSafeCounter.h"

/**
 * PHASE 04 — 主线程命令队列。
 *
 * HTTP 回调线程只做 JSON 解析/校验并投递命令，立即获得 operation_id；
 * 实际工具执行由 FTSTicker 在 Game Thread 每帧消费一条（全局串行，
 * 满足“同一资产串行”的最低要求）。
 * 跨线程只传递 FString / TSharedPtr<FJsonObject> 等可复制数据，
 * 不跨线程持有裸 UObject*。
 */
class FAIOperationQueue
{
public:
	static FAIOperationQueue& Get();

	/** 有界队列上限（pending 命令数），满时入队失败返回 RESOURCE_BUSY。 */
	static constexpr int32 MaxPendingCommands = 64;
	/** 已完成记录保留上限。 */
	static constexpr int32 MaxRecords = 256;
	/** 同步兼容路径的有界等待上限（秒）。 */
	static constexpr double SyncWaitTimeoutSeconds = 120.0;

	void Start();
	void Shutdown();
	bool IsAccepting() const;
	int32 GetPendingCount() const;

	/** 任意线程。成功返回 operation_id；队列满或已关闭返回空串。 */
	FString Enqueue(const FString& ToolName, const TSharedPtr<FJsonObject>& Params);

	/** 任意线程。等待终态（SUCCEEDED/FAILED），超时返回 false。 */
	bool WaitForCompletion(const FString& OperationId, double TimeoutSeconds) const;

	/** 仅 GameThread。就地按序执行待处理命令，供同步等待前调用，避免 GameThread 自锁。 */
	void PumpOnGameThread();

	/** 任意线程。返回 operation 结构化状态 JSON；未找到返回 nullptr。 */
	TSharedPtr<FJsonObject> GetOperationJson(const FString& OperationId) const;

private:
	FAIOperationQueue() = default;

	enum class EOperationStatus : uint8
	{
		Queued,
		Running,
		Succeeded,
		Failed
	};

	struct FOperationRecord
	{
		FString OperationId;
		FString ToolName;
		EOperationStatus Status = EOperationStatus::Queued;
		bool bSuccess = false;
		FString Message;
		FString ErrorCode;
		TSharedPtr<FJsonObject> Data;
		double CreatedAtSeconds = 0.0;
		double StartedAtSeconds = 0.0;
		double FinishedAtSeconds = 0.0;
	};

	struct FQueuedCommand
	{
		FString OperationId;
		FString ToolName;
		TSharedPtr<FJsonObject> Params;
	};

	bool Tick(float DeltaTime);
	void CompleteRecord(const TSharedPtr<FOperationRecord>& Record, const FAIToolResponse& Response);
	void PruneRecords();
	static const TCHAR* StatusToString(EOperationStatus Status);

	TQueue<FQueuedCommand, EQueueMode::Mpsc> Pending;
	FThreadSafeCounter PendingCount;

	mutable FCriticalSection RecordsMutex;
	TMap<FString, TSharedPtr<FOperationRecord>> Records;

	FTSTicker::FDelegateHandle TickerHandle;
	FThreadSafeBool bAccepting = false;
};
