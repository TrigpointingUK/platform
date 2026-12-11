import { useCallback, useRef, useState } from "react";
import { useAuth0 } from "@auth0/auth0-react";
import { requireAccessToken } from "../lib/authenticatedFetch";

const API_BASE = import.meta.env.VITE_API_BASE as string;

// The chat API is admin only, so request a token carrying api:admin. Use the
// same audience/scope as the admin pages so Auth0 reuses that cached token.
const AUTH0_AUDIENCE = import.meta.env.VITE_AUTH0_AUDIENCE as string | undefined;
const CHAT_SCOPE = "openid profile email api:write api:read-pii api:admin";
const CHAT_AUTH_PARAMS: { scope: string; audience?: string } = AUTH0_AUDIENCE
  ? { audience: AUTH0_AUDIENCE, scope: CHAT_SCOPE }
  : { scope: CHAT_SCOPE };

const ADMIN_ACCESS_MESSAGE =
  "Chat needs admin access. Open an admin page to re-authorise, then try again.";

export interface ChatMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  toolCalls?: { tool: string; input: Record<string, unknown> }[];
  isStreaming?: boolean;
}

interface SSEEvent {
  type: "text_delta" | "tool_use" | "done" | "error";
  text?: string;
  tool?: string;
  input?: Record<string, unknown>;
  message?: string;
}

export function useChat() {
  const { getAccessTokenSilently } = useAuth0();
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [isLoading, setIsLoading] = useState(false);
  const abortRef = useRef<AbortController | null>(null);

  const sendMessage = useCallback(
    async (content: string) => {
      const userMsg: ChatMessage = {
        id: crypto.randomUUID(),
        role: "user",
        content,
      };

      const assistantMsg: ChatMessage = {
        id: crypto.randomUUID(),
        role: "assistant",
        content: "",
        toolCalls: [],
        isStreaming: true,
      };

      setMessages((prev) => [...prev, userMsg, assistantMsg]);
      setIsLoading(true);

      const history = messages.concat(userMsg).map((m) => ({
        role: m.role,
        content: m.content,
      }));

      abortRef.current = new AbortController();

      try {
        let token: string;
        try {
          token = await requireAccessToken(getAccessTokenSilently, {
            authorizationParams: CHAT_AUTH_PARAMS,
          });
        } catch {
          throw new Error(ADMIN_ACCESS_MESSAGE);
        }

        const response = await fetch(`${API_BASE}/v1/chat`, {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            Authorization: `Bearer ${token}`,
          },
          body: JSON.stringify({ messages: history }),
          signal: abortRef.current.signal,
        });

        if (response.status === 401 || response.status === 403) {
          throw new Error(ADMIN_ACCESS_MESSAGE);
        }
        if (!response.ok || !response.body) {
          throw new Error(`HTTP ${response.status}`);
        }

        const reader = response.body.getReader();
        const decoder = new TextDecoder();
        let buffer = "";

        while (true) {
          const { done, value } = await reader.read();
          if (done) break;

          buffer += decoder.decode(value, { stream: true });
          const lines = buffer.split("\n");
          buffer = lines.pop() || "";

          for (const line of lines) {
            if (!line.startsWith("data: ")) continue;
            const json = line.slice(6).trim();
            if (!json) continue;

            let event: SSEEvent;
            try {
              event = JSON.parse(json);
            } catch {
              continue;
            }

            if (event.type === "text_delta" && event.text) {
              setMessages((prev) => {
                const updated = [...prev];
                const last = updated[updated.length - 1];
                if (last.role === "assistant") {
                  updated[updated.length - 1] = {
                    ...last,
                    content: last.content + event.text,
                  };
                }
                return updated;
              });
            } else if (event.type === "tool_use" && event.tool) {
              setMessages((prev) => {
                const updated = [...prev];
                const last = updated[updated.length - 1];
                if (last.role === "assistant") {
                  updated[updated.length - 1] = {
                    ...last,
                    toolCalls: [
                      ...(last.toolCalls || []),
                      { tool: event.tool!, input: event.input || {} },
                    ],
                  };
                }
                return updated;
              });
            } else if (event.type === "error") {
              setMessages((prev) => {
                const updated = [...prev];
                const last = updated[updated.length - 1];
                if (last.role === "assistant") {
                  updated[updated.length - 1] = {
                    ...last,
                    content:
                      last.content ||
                      `Error: ${event.message || "Something went wrong."}`,
                    isStreaming: false,
                  };
                }
                return updated;
              });
            }
          }
        }
      } catch (err) {
        if ((err as Error).name !== "AbortError") {
          setMessages((prev) => {
            const updated = [...prev];
            const last = updated[updated.length - 1];
            if (last?.role === "assistant") {
              updated[updated.length - 1] = {
                ...last,
                content:
                  last.content ||
                  ((err as Error).message === ADMIN_ACCESS_MESSAGE
                    ? ADMIN_ACCESS_MESSAGE
                    : "Sorry, something went wrong. Please try again."),
                isStreaming: false,
              };
            }
            return updated;
          });
        }
      } finally {
        setMessages((prev) => {
          const updated = [...prev];
          const last = updated[updated.length - 1];
          if (last?.role === "assistant" && last.isStreaming) {
            updated[updated.length - 1] = { ...last, isStreaming: false };
          }
          return updated;
        });
        setIsLoading(false);
        abortRef.current = null;
      }
    },
    [messages, getAccessTokenSilently]
  );

  const stopStreaming = useCallback(() => {
    abortRef.current?.abort();
  }, []);

  const clearMessages = useCallback(() => {
    setMessages([]);
  }, []);

  return { messages, isLoading, sendMessage, stopStreaming, clearMessages };
}
