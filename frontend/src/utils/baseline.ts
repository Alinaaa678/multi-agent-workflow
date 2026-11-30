/**
 * 设计规格基线相关纯函数（从 BaselineCard 拆出）。
 * 同时读取设计基线与其绑定的 R1 内容哈希；旧规格仍走 phase1_source 兼容路径。
 */

export interface BaselineFacts {
  baselineId?: string;
  projectId?: string;
  revision?: number;
  parentId?: string;
  r1Version?: string;
  r1Id?: string;
  r1Revision?: number;
  parentR1Id?: string;
  r1Sha256?: string;
  sha256?: string;
  confirmedBy: string[];
  generationSource: string;
}

/** 优先读取新 baseline，兼容只含 phase1_source 的旧规格。 */
export function factsFromDesignSpec(spec: Record<string, unknown> | null): BaselineFacts | null {
  if (!spec) return null;
  const legacy = (spec.phase1_source ?? {}) as Record<string, unknown>;
  const source = (spec.baseline ?? legacy) as Record<string, unknown>;
  return {
    baselineId: typeof source.baseline_id === 'string'
      ? source.baseline_id
      : typeof legacy.run_id === 'string' ? legacy.run_id : undefined,
    projectId: typeof source.project_id === 'string'
      ? source.project_id
      : typeof spec.project_id === 'string' ? spec.project_id : undefined,
    revision: typeof source.revision === 'number' ? source.revision : undefined,
    parentId: typeof source.parent_baseline_id === 'string' ? source.parent_baseline_id : undefined,
    r1Version: typeof source.r1_version === 'string' ? source.r1_version : undefined,
    r1Id: typeof source.r1_id === 'string' ? source.r1_id : undefined,
    r1Revision: typeof source.r1_revision === 'number' ? source.r1_revision : undefined,
    parentR1Id: typeof source.parent_r1_id === 'string' ? source.parent_r1_id : undefined,
    r1Sha256: typeof source.r1_sha256 === 'string' ? source.r1_sha256 : undefined,
    sha256: typeof source.sha256 === 'string' ? source.sha256 : undefined,
    confirmedBy: Array.isArray(source.confirmed_by) ? (source.confirmed_by as string[]) : [],
    generationSource: typeof source.generation_source === 'string'
      ? source.generation_source
      : typeof spec.generation_source === 'string' ? spec.generation_source : 'unknown',
  };
}
