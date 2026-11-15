import { ref, watch, type Ref } from "vue";
import type { AdminRequest } from "./useAdminSession";
import type {
  SkillCapability,
  SkillCompetence,
  SkillLimit,
} from "../composables/useCompanion";
import { errorText } from "./format";

// 管理端的技能面板数据。管理窗只有一条 WS（`useAdminSession` 的 bridge），
// 所以这里不引 `useCompanion`：同一扇窗开两个组合式实例会得到两条 WS、
// 两套轮询，正是 InitiativesPanel 的注释里记过的那次事故。
//
// 形状与主窗一致（`skill.list` 的 `capabilities`、`skill.explain` 的 payload、
// `skill.competence` 的 payload），面板因此可以原样复用。

export interface AdminSkills {
  skills: Ref<SkillCapability[]>;
  error: Ref<string>;
  limits: Ref<Record<string, SkillLimit | undefined>>;
  limitError: Ref<string>;
  competences: Ref<Record<string, SkillCompetence | undefined>>;
  competenceError: Ref<string>;
  refresh: () => Promise<void>;
  setEnabled: (skillId: string, enabled: boolean) => Promise<unknown>;
  remove: (skillId: string) => Promise<unknown>;
  explain: (skillId: string) => Promise<SkillLimit | null>;
  readCompetence: (skillId: string) => Promise<SkillCompetence | null>;
}

export function useAdminSkills(
  request: AdminRequest,
  authed: Ref<boolean>,
): AdminSkills {
  const skills = ref<SkillCapability[]>([]);
  const error = ref("");
  const limits = ref<Record<string, SkillLimit | undefined>>({});
  const limitError = ref("");
  const competences = ref<Record<string, SkillCompetence | undefined>>({});
  const competenceError = ref("");

  function apply(payload: Record<string, unknown>): void {
    skills.value = (payload.capabilities as SkillCapability[]) ?? [];
  }

  async function refresh(): Promise<void> {
    if (!authed.value) return;
    try {
      apply(await request("skill.list"));
      error.value = "";
    } catch (cause) {
      error.value = "技能列表读取失败：" + errorText(cause);
    }
  }

  // Core 对每个动作都回一份新的 `skill.state`，所以列表始终从 Core 重读，
  // 不在本地改一行：一处事实来源，且 `applied: false` 的空操作仍然看得见。
  async function mutate(type: string, skillId: string): Promise<unknown> {
    try {
      const payload = await request(type, { skill_id: skillId });
      apply(payload);
      error.value = "";
      return payload;
    } catch (cause) {
      error.value = "技能操作失败：" + errorText(cause);
      return undefined;
    }
  }

  function setEnabled(skillId: string, enabled: boolean): Promise<unknown> {
    return mutate(enabled ? "skill.enable" : "skill.disable", skillId);
  }

  function remove(skillId: string): Promise<unknown> {
    return mutate("skill.delete", skillId);
  }

  // 「为什么」与「记录」按 id 分开存：两行同时展开时不能互相覆盖，也不进
  // 列表缓存——判定随时在动，放在旁边的旧解释比没有更糟。
  async function explain(skillId: string): Promise<SkillLimit | null> {
    try {
      const limit = (await request("skill.explain", {
        skill_id: skillId,
      })) as unknown as SkillLimit;
      limits.value = { ...limits.value, [skillId]: limit };
      limitError.value = "";
      return limit;
    } catch (cause) {
      limitError.value = "解释读取失败：" + errorText(cause);
      return null;
    }
  }

  async function readCompetence(skillId: string): Promise<SkillCompetence | null> {
    try {
      const competence = (await request("skill.competence", {
        skill_id: skillId,
      })) as unknown as SkillCompetence;
      competences.value = { ...competences.value, [skillId]: competence };
      competenceError.value = "";
      return competence;
    } catch (cause) {
      competenceError.value = "记录读取失败：" + errorText(cause);
      return null;
    }
  }

  watch(
    authed,
    (ready) => {
      if (ready) void refresh();
    },
  );

  return {
    skills,
    error,
    limits,
    limitError,
    competences,
    competenceError,
    refresh,
    setEnabled,
    remove,
    explain,
    readCompetence,
  };
}
