/**
 * E-3：从 B02 真实接口轮询观测与模型调用。
 *
 * 约束与 useTaskRun 一致：
 * - 真实接口失败时不得用模拟数据冒充；保留最近一次成功快照并标记错误；
 * - mock 运行没有模型调用时返回空数组（空态由界面显示，不伪造行）；
 * - 卸载时清理定时器与在途请求。
 */

import { useCallback, useEffect, useState } from 'react';
import {
  listDiscussionObservations,
  listModelCalls,
  listObservations,
  type ModelCall,
  type ModelCallQuery,
  type Observation,
} from '../api/workbenchApi';

export interface UseObservationOptions {
  baseUrl: string;
  runId: string;
  discussionRunId?: string | null;
  enabled?: boolean;
  pollIntervalMs?: number;
}

export interface ObservationState {
  observations: Observation[];
  modelCalls: ModelCall[];
  loading: boolean;
  error: string | null;
  lastUpdated: string | null;
  reload: () => void;
  queryCalls: (filters: ModelCallQuery, signal: AbortSignal) => Promise<ModelCall[]>;
}

export function useObservation(options: UseObservationOptions): ObservationState {
  const { baseUrl, runId, discussionRunId, enabled = true, pollIntervalMs = 3000 } = options;
  const key = JSON.stringify([baseUrl, runId, discussionRunId]);
  const [snapshot, setSnapshot] = useState<{
    key: string; observations: Observation[]; modelCalls: ModelCall[]; lastUpdated: string;
  } | null>(null);
  const [loadingKey, setLoadingKey] = useState<string | null>(null);
  const [failure, setFailure] = useState<{ key: string; message: string } | null>(null);
  const [tick, setTick] = useState(0);

  const reload = useCallback(() => setTick((value) => value + 1), []);
  const queryCalls = useCallback(async (filters: ModelCallQuery, signal: AbortSignal) => {
    const runIds = [...new Set([discussionRunId, runId].filter((id): id is string => Boolean(id)))];
    const pages = await Promise.all(runIds.map((id) => listModelCalls(baseUrl, id, filters, signal)));
    return pages.flatMap((page) => page.model_calls)
      .sort((a, b) => Date.parse(a.occurred_at) - Date.parse(b.occurred_at));
  }, [baseUrl, discussionRunId, runId]);

  useEffect(() => {
    if (!enabled || !runId) {
      return;
    }
    let cancelled = false;
    let inFlight = false;
    const controller = new AbortController();

    const load = async () => {
      if (inFlight) return;
      inFlight = true;
      setLoadingKey(key);
      try {
        const [obsResult, callResult, discussion, discussionCalls] = await Promise.all([
          listObservations(baseUrl, runId, { limit: 500 }, controller.signal),
          listModelCalls(baseUrl, runId, { limit: 500 }, controller.signal),
          discussionRunId ? listDiscussionObservations(baseUrl, discussionRunId, { limit: 500 }, controller.signal) : null,
          discussionRunId ? listModelCalls(baseUrl, discussionRunId, { limit: 500 }, controller.signal) : null,
        ]);
        if (cancelled) return;
        setSnapshot({
          key,
          observations: [...(discussion?.observations ?? []), ...(obsResult.observations ?? [])],
          modelCalls: [...(discussionCalls?.model_calls ?? []), ...(callResult.model_calls ?? [])],
          lastUpdated: new Date().toISOString(),
        });
        setFailure(null);
      } catch (reason) {
        if (cancelled) return;
        // 保留最近一次成功数据；标记降级，绝不填充模拟数据。
        setFailure({ key, message: reason instanceof Error ? reason.message : String(reason) });
      } finally {
        inFlight = false;
        if (!cancelled) setLoadingKey(null);
      }
    };

    void load();
    const timer = pollIntervalMs > 0 ? window.setInterval(() => void load(), pollIntervalMs) : undefined;
    return () => {
      cancelled = true;
      controller.abort();
      if (timer !== undefined) window.clearInterval(timer);
    };
  }, [baseUrl, runId, discussionRunId, enabled, key, pollIntervalMs, tick]);

  const active = enabled && Boolean(runId);
  const current = active && snapshot?.key === key ? snapshot : null;
  return {
    observations: current?.observations ?? [],
    modelCalls: current?.modelCalls ?? [],
    loading: active && loadingKey === key,
    error: active && failure?.key === key ? failure.message : null,
    lastUpdated: current?.lastUpdated ?? null,
    reload,
    queryCalls,
  };
}
