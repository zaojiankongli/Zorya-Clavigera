// 管理端分区注册表：侧栏分组、顶部状态条和 location.hash 共用同一份 id 清单。
export type AdminSectionId =
  | "overview"
  | "channels"
  | "models"
  | "memory"
  | "autonomy"
  | "broadcast"
  | "appearance"
  | "system";

export type AdminSectionMeta = {
  id: AdminSectionId;
  label: string;
  hint: string;
};

export type AdminNavGroup = {
  id: string;
  label: string;
  sections: AdminSectionMeta[];
};

export const ADMIN_NAV_GROUPS: AdminNavGroup[] = [
  {
    id: "runtime",
    label: "运行状态",
    sections: [
      { id: "overview", label: "概览", hint: "服务健康、模型档位与她的自主状态，一眼看清" },
    ],
  },
  {
    id: "services",
    label: "连接与服务",
    sections: [
      { id: "channels", label: "渠道与连接", hint: "本地网关、平台适配器与 QQ 身份配对" },
      { id: "models", label: "模型与声音", hint: "自定义 Provider 配置与本机音频设备" },
    ],
  },
  {
    id: "content",
    label: "她的内容",
    sections: [
      { id: "memory", label: "数据与记忆", hint: "记忆系统读数与检索、隐私保险库、容量与备份" },
      { id: "autonomy", label: "她的自主", hint: "主动开口的三项授权与预算" },
    ],
  },
  {
    id: "presentation",
    label: "播出与呈现",
    sections: [
      { id: "broadcast", label: "推流与播出", hint: "共处会话、直播情节与播出联动" },
      { id: "appearance", label: "外观", hint: "形象呈现、主题与场景" },
    ],
  },
  {
    id: "maintenance",
    label: "维护",
    sections: [
      { id: "system", label: "系统", hint: "诊断读数、实例身份与本机连接" },
    ],
  },
];

export const ADMIN_SECTION_IDS: AdminSectionId[] = ADMIN_NAV_GROUPS.flatMap(
  (group) => group.sections.map((section) => section.id),
);

export const ADMIN_DEFAULT_SECTION: AdminSectionId = "overview";

export function isAdminSectionId(value: string): value is AdminSectionId {
  return ADMIN_SECTION_IDS.some((id) => id === value);
}

export function adminSectionMeta(id: AdminSectionId): AdminSectionMeta {
  for (const group of ADMIN_NAV_GROUPS) {
    for (const section of group.sections) {
      if (section.id === id) return section;
    }
  }
  throw new Error("未知的管理端分区：" + id);
}
