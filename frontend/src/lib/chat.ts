import { API_BASE_URL } from "@/lib/health";

export interface ChatResponse {
  conversation_id: string;
  response: string;
  model: string;
  status: "completed";
  duration_ms: number | null;
}

export interface ChatStatusResponse {
  reachable: boolean;
  model: string;
  model_available: boolean;
  status: "ready" | "model_missing" | "unavailable" | "error";
  detail: string;
}

export interface ChatMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  model?: string;
  durationMs?: number | null;
  createdAt: string;
}

export interface ConversationSummary {
  conversation_id: string;
  title: string;
  message_count: number;
  created_at: string;
  updated_at: string;
}

export interface PersistedMessage {
  message_id: string;
  conversation_id: string;
  role: "user" | "assistant";
  content: string;
  model: string | null;
  duration_ms: number | null;
  created_at: string;
}

async function extractErrorDetail(
  response: Response,
  fallback: string
): Promise<string> {
  try {
    const body = (await response.json()) as { detail?: unknown };
    if (typeof body.detail === "string" && body.detail.trim()) {
      return body.detail;
    }
    if (Array.isArray(body.detail) && body.detail.length > 0) {
      const first = body.detail[0] as { msg?: unknown };
      if (typeof first?.msg === "string" && first.msg.trim()) {
        return first.msg;
      }
    }
  } catch {
    // Ignore non-JSON error body and return fallback message.
  }
  return fallback;
}

export async function fetchChatStatus(): Promise<ChatStatusResponse> {
  const response = await fetch(`${API_BASE_URL}/api/chat/status`, {
    method: "GET",
    headers: {
      Accept: "application/json",
    },
    cache: "no-store",
    signal: AbortSignal.timeout(5000),
  });

  if (!response.ok) {
    const detail = await extractErrorDetail(
      response,
      `Status check failed with HTTP ${response.status}`
    );
    throw new Error(detail);
  }

  return (await response.json()) as ChatStatusResponse;
}

export async function sendChatMessage(
  message: string,
  conversationId?: string | null
): Promise<ChatResponse> {
  const payload: { message: string; conversation_id?: string } = { message };
  if (conversationId) {
    payload.conversation_id = conversationId;
  }

  const response = await fetch(`${API_BASE_URL}/api/chat`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Accept: "application/json",
    },
    body: JSON.stringify(payload),
    signal: AbortSignal.timeout(130000),
  });

  if (!response.ok) {
    const detail = await extractErrorDetail(
      response,
      `Chat request failed with HTTP ${response.status}`
    );
    throw new Error(detail);
  }

  return (await response.json()) as ChatResponse;
}

export async function fetchConversations(): Promise<ConversationSummary[]> {
  const response = await fetch(`${API_BASE_URL}/api/conversations`, {
    method: "GET",
    headers: { Accept: "application/json" },
    cache: "no-store",
    signal: AbortSignal.timeout(5000),
  });

  if (!response.ok) {
    const detail = await extractErrorDetail(
      response,
      `Failed to load conversations (HTTP ${response.status})`
    );
    throw new Error(detail);
  }

  const data = (await response.json()) as {
    conversations: ConversationSummary[];
  };
  return data.conversations;
}

export async function fetchConversationMessages(
  conversationId: string
): Promise<ChatMessage[]> {
  const response = await fetch(
    `${API_BASE_URL}/api/conversations/${encodeURIComponent(conversationId)}/messages`,
    {
      method: "GET",
      headers: { Accept: "application/json" },
      cache: "no-store",
      signal: AbortSignal.timeout(5000),
    }
  );

  if (!response.ok) {
    const detail = await extractErrorDetail(
      response,
      `Failed to load messages (HTTP ${response.status})`
    );
    throw new Error(detail);
  }

  const data = (await response.json()) as {
    conversation_id: string;
    messages: PersistedMessage[];
  };
  return data.messages.map((msg) => ({
    id: msg.message_id,
    role: msg.role,
    content: msg.content,
    model: msg.model ?? undefined,
    durationMs: msg.duration_ms,
    createdAt: msg.created_at,
  }));
}
