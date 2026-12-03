import type { Task } from '../types/task';

/** 在最新计划上重放用户对任务列表、目标和依赖的修改。 */
export function reapplyPlanDraft(base: Task[], draft: Task[], latest: Task[]): Task[] {
  const baseById = new Map(base.map((task) => [task.task_id, task]));
  const draftById = new Map(draft.map((task) => [task.task_id, task]));
  const latestById = new Map(latest.map((task) => [task.task_id, task]));
  const removed = base.filter((task) => !draftById.has(task.task_id));
  for (const task of removed) latestById.delete(task.task_id);

  for (const edited of draft) {
    const id = edited.task_id;
    const original = baseById.get(id);
    const current = latestById.get(id);
    if (!original) {
      if (current) throw new Error(`任务编号 ${id} 已在最新计划中使用。`);
      latestById.set(id, edited);
      continue;
    }

    const goalChanged = edited.goal !== original.goal;
    const addedDependencies = edited.depends_on.filter((parent) => !original.depends_on.includes(parent));
    const removedDependencies = new Set(original.depends_on.filter((parent) => !edited.depends_on.includes(parent)));
    if (!goalChanged && !addedDependencies.length && !removedDependencies.size) continue;
    if (!current) throw new Error(`最新计划已删除任务 ${id}，无法应用对此任务的修改。`);
    if (goalChanged && current.goal !== original.goal && current.goal !== edited.goal) {
      throw new Error(`任务 ${id} 的目标已在最新计划中修改，请核对草稿。`);
    }

    latestById.set(id, {
      ...current,
      goal: goalChanged ? edited.goal : current.goal,
      depends_on: [...new Set([
        ...current.depends_on.filter((parent) => !removedDependencies.has(parent)),
        ...addedDependencies,
      ])],
    });
  }

  const result = [...latestById.values()];
  for (const task of result) {
    const missing = task.depends_on.find((parent) => !latestById.has(parent));
    if (missing) throw new Error(`任务 ${task.task_id} 依赖已删除的任务 ${missing}。`);
  }
  return result;
}
