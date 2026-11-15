import { ref, watch, type Ref } from "vue";
import type { AdminRequest } from "./useAdminSession";
import type { ToolApprovalItem } from "../components/SettingsPanel.vue";
import { errorText } from "./format";

// 管理端的工具批准数据。
//
// 待批准属于工具运行时，不属于某一条连接：发起回合的窗口与正在看的窗口可能
// 是两扇。所以这里不订阅事件，而是问 Core 要清单（`tool.approvals`，回包
// 沿用 `tool.result`）。「最近一次工具结果」与「最近打开的链接」是连接内的
// 观察，管理窗看不到，因此挂载时不显示那两行（`show-tool-observations=false`）。

export interface AdminSettings {
  pendingApprovals: Ref<ToolApprovalItem[]>;
  approvalsError: Ref<string>;
  refreshApprovals: () => Promise<void>;
  approve: (operationId: string) => Promise<unknown>;
  reject: (operationId: string) => Promise<unknown>;
}

type ApprovalRow = {
  operation_id?: unknown;
  name?: unknown;
  args?: unknown;
  expires_in_s?: unknown;
};

export function useAdminSettings(
  request: AdminRequest,
  authed: Ref<boolean>,
): AdminSettings {
  const pendingApprovals = ref<ToolApprovalItem[]>([]);
  const approvalsError = ref("");

  async function refreshApprovals(): Promise<void> {
    if (!authed.value) return;
    try {
      const payload = await request("tool.approvals", {});
      const rows = (payload.approvals as ApprovalRow[] | undefined) ?? [];
      const receivedAt = Date.now();
      pendingApprovals.value = rows
        .filter((row) => typeof row.operation_id === "string" && String(row.operation_id))
        .map((row) => ({
          operation_id: String(row.operation_id),
          name: typeof row.name === "string" ? row.name : "",
          args: (row.args as Record<string, unknown> | undefined) ?? {},
          expires_in_s: typeof row.expires_in_s === "number" ? row.expires_in_s : null,
          received_at: receivedAt,
        }));
      approvalsError.value = "";
    } catch (cause) {
      approvalsError.value = "待批准清单读取失败：" + errorText(cause);
    }
  }

  // 回答之后重读清单：Core 是记录，界面不本地删行。
  async function answer(type: string, operationId: string): Promise<unknown> {
    try {
      const payload = await request(type, { operation_id: operationId });
      await refreshApprovals();
      return payload;
    } catch (cause) {
      // 先重读再报错：refreshApprovals 成功时会清空 approvalsError，先报错会被
      // 它抹掉——一次失败的回答于是看起来什么都没发生。
      await refreshApprovals();
      approvalsError.value = "处理工具请求失败：" + errorText(cause);
      return undefined;
    }
  }

  watch(
    authed,
    (ready) => {
      if (ready) void refreshApprovals();
    },
  );

  return {
    pendingApprovals,
    approvalsError,
    refreshApprovals,
    approve: (operationId: string) => answer("tool.approve", operationId),
    reject: (operationId: string) => answer("tool.reject", operationId),
  };
}
