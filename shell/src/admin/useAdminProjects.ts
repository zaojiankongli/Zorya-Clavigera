import { ref, watch, type Ref } from "vue";
import type { AdminRequest } from "./useAdminSession";
import type { Agreement } from "../composables/useCompanion";
import { errorText } from "./format";

// 管理端的项目面板数据：约定、对话模型是否配置、以及「证据来源会话」。
//
// 项目本身（列表、版本、步骤）由 ProjectPanel 自己经 `send` 读取；这里只补它
// 需要的三样外部状态。管理窗没有聊天上下文，所以「跑一步」要挑一段会话作为
// 证据来源——这是主窗不需要、而管理端必须显式给出的一项。

export interface AdminProjects {
  agreements: Ref<Agreement[]>;
  agreementBusy: Ref<boolean>;
  agreementError: Ref<string>;
  chatConfigured: Ref<boolean>;
  conversations: Ref<{ id: string; title: string; updated_at: string }[]>;
  conversationsError: Ref<string>;
  conversationId: Ref<string>;
  // 每次收到 project.updated 就加一；ProjectPanel 拿它当重新读取的信号。
  projectRevision: Ref<number>;
  addAgreement: (text: string) => Promise<void>;
  supersedeAgreement: (agreementId: string, text: string) => Promise<void>;
}

const CONVERSATION_LIMIT = 20;

export function useAdminProjects(
  request: AdminRequest,
  authed: Ref<boolean>,
  onEvent?: (handler: (type: string) => void) => () => void,
): AdminProjects {
  const agreements = ref<Agreement[]>([]);
  const agreementBusy = ref(false);
  const agreementError = ref("");
  const chatConfigured = ref(false);
  const conversations = ref<{ id: string; title: string; updated_at: string }[]>([]);
  const conversationsError = ref("");
  // 默认选最近一段会话：多数时候它就是要引用的那一段，用户仍可改。
  const conversationId = ref("");
  const projectRevision = ref(0);

  async function refreshAgreements(): Promise<void> {
    if (!authed.value) return;
    try {
      const payload = await request("agreement.list");
      agreements.value = (payload.agreements as Agreement[] | undefined) ?? [];
    } catch (cause) {
      agreementError.value = "约定读取失败：" + errorText(cause);
    }
  }

  async function refreshHealth(): Promise<void> {
    if (!authed.value) return;
    try {
      const payload = await request("health.get");
      const providers = payload.providers as Record<string, string> | undefined;
      chatConfigured.value = providers?.chat === "configured";
    } catch {
      // 读不到健康状态时按「未配置」显示：宁可少说一句也不假装能联网。
      chatConfigured.value = false;
    }
  }

  async function refreshConversations(): Promise<void> {
    if (!authed.value) return;
    try {
      const payload = await request("conversation.list", { limit: CONVERSATION_LIMIT });
      conversations.value =
        (payload.conversations as { id: string; title: string; updated_at: string }[] | undefined) ??
        [];
      if (!conversationId.value && conversations.value.length) {
        conversationId.value = conversations.value[0].id;
      }
      conversationsError.value = "";
    } catch (cause) {
      // 选不到会话等于跑不了步骤：空清单会让人以为「你没有会话」，把读失败说出来。
      conversationsError.value = "会话清单读取失败：" + errorText(cause);
    }
  }

  async function addAgreement(text: string): Promise<void> {
    const body = text.trim();
    if (!body) return;
    agreementBusy.value = true;
    agreementError.value = "";
    try {
      await request("agreement.add", { text: body, source: "user", actor: "user" });
      await refreshAgreements();
    } catch (cause) {
      agreementError.value = "写约定失败：" + errorText(cause);
    } finally {
      agreementBusy.value = false;
    }
  }

  // 没有「删除」：存储的词表是 supersede（换一句），界面就给这一种。
  async function supersedeAgreement(agreementId: string, text: string): Promise<void> {
    const body = text.trim();
    if (!body) return;
    agreementBusy.value = true;
    agreementError.value = "";
    try {
      await request("agreement.supersede", {
        agreement_id: agreementId,
        text: body,
        actor: "user",
      });
      await refreshAgreements();
    } catch (cause) {
      agreementError.value = "替换约定失败：" + errorText(cause);
    } finally {
      agreementBusy.value = false;
    }
  }

  watch(
    authed,
    (ready) => {
      if (!ready) return;
      void refreshAgreements();
      void refreshHealth();
      void refreshConversations();
    },
  );

  // 她的自主步骤写进项目之后 Core 会广播 project.updated；这条推送不来自任何一次
  // 请求。不订阅的话，这一页停在打开时读到的那一份，用户得点一次刷新才看得见。
  onEvent?.((type) => {
    if (type === "project.updated") projectRevision.value += 1;
  });

  return {
    agreements,
    agreementBusy,
    agreementError,
    conversationsError,
    chatConfigured,
    conversations,
    conversationId,
    projectRevision,
    addAgreement,
    supersedeAgreement,
  };
}
