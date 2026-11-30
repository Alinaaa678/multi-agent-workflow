/**
 * 设计规格基线相关纯函数（从 BaselineCard 拆出）。
 *
 * 基线 = baseline_id / project_id / revision / parent_baseline_id / r1_version / design_spec / sha256 / confirmed_by / generation_source。
 * 当前后端 design spec 只带 phase1_source（run_id / r1_version / generation_source / confirmed_by），
 * 因此 revision / parent / sha256 先显示为"待后端补齐"的占位，不伪造值。
 */

export interface BaselineFacts {
  baselineId?: string;
  projectId?: string;
  revision?: number;
  parentId?: string;
  r1Version?: string;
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
    sha256: typeof source.sha256 === 'string' ? source.sha256 : undefined,
    confirmedBy: Array.isArray(source.confirmed_by) ? (source.confirmed_by as string[]) : [],
    generationSource: typeof source.generation_source === 'string'
      ? source.generation_source
      : typeof spec.generation_source === 'string' ? spec.generation_source : 'unknown',
  };
}
