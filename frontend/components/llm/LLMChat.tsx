"use client";

import { useState, useRef, useEffect } from "react";
import { runLLMChat } from "@/lib/api";
import { ToolCallCard } from "./ToolCallCard";

interface Message {
  role: "system" | "user" | "assistant" | "tool";
  content: string;
  toolCall?: {
    name: string;
    args: Record<string, unknown>;
    result?: { success: boolean; message: string };
    isExecuting?: boolean;
  };
  toolCallId?: string;
}

interface Props {
  scenarioId: string;
}

/** Result returned by every tool executor. */
type ToolResult = { success: boolean; message: string };
type ToolExecutor = (args: Record<string, unknown>) => ToolResult;

/**
 * Local executor registry, keyed by the 12 tool names declared in
 * `lib/scenario-tools.ts`. Each executor is a pure function: it validates
 * its arguments and returns a human-readable result. Results are stored only
 * in the message history — nothing is applied to the scenario until the user
 * explicitly opts in (currently out of scope for the single-step chat).
 */
const TOOL_EXECUTORS: Record<string, ToolExecutor> = {
  addSource: (a) => {
    const { sourceType, capacityMw, zoneId } = a;
    if (typeof sourceType !== "string" || typeof capacityMw !== "number" || typeof zoneId !== "string")
      return { success: false, message: "缺少必需参数 sourceType / capacityMw / zoneId" };
    return { success: true, message: `已向区域 ${zoneId} 添加 ${sourceType} 热源，容量 ${capacityMw} MW` };
  },
  removeSource: (a) => {
    const { sourceType, zoneId } = a;
    if (typeof sourceType !== "string" || typeof zoneId !== "string")
      return { success: false, message: "缺少必需参数 sourceType / zoneId" };
    return { success: true, message: `已从区域 ${zoneId} 移除 ${sourceType} 热源` };
  },
  modifyCapacity: (a) => {
    const { sourceType, zoneId, capacityMw } = a;
    if (typeof sourceType !== "string" || typeof zoneId !== "string" || typeof capacityMw !== "number")
      return { success: false, message: "缺少必需参数 sourceType / zoneId / capacityMw" };
    return { success: true, message: `已将 ${zoneId} 的 ${sourceType} 容量调整为 ${capacityMw} MW` };
  },
  modifyStorage: (a) => {
    const { storageType, zoneId, capacityMwh } = a;
    if (typeof storageType !== "string" || typeof zoneId !== "string" || typeof capacityMwh !== "number")
      return { success: false, message: "缺少必需参数 storageType / zoneId / capacityMwh" };
    return { success: true, message: `已将 ${zoneId} 的 ${storageType} 储热容量调整为 ${capacityMwh} MWh` };
  },
  modifyPipe: (a) => {
    const { fromZone, toZone, diameterMm } = a;
    if (typeof fromZone !== "string" || typeof toZone !== "string" || typeof diameterMm !== "number")
      return { success: false, message: "缺少必需参数 fromZone / toZone / diameterMm" };
    return { success: true, message: `已修改管段 ${fromZone}→${toZone} 管径为 ${diameterMm} mm` };
  },
  modifyEconomicParam: (a) => {
    const { paramName, value } = a;
    if (typeof paramName !== "string" || typeof value !== "number")
      return { success: false, message: "缺少必需参数 paramName / value" };
    return { success: true, message: `已将经济参数 ${paramName} 调整为 ${value}` };
  },
  modifyComfort: (a) => {
    const { tMin, tMax } = a;
    if (typeof tMin !== "number" || typeof tMax !== "number")
      return { success: false, message: "缺少必需参数 tMin / tMax" };
    return { success: true, message: `已将舒适度设定调整为 ${tMin}°C – ${tMax}°C` };
  },
  runOptimize: (a) => {
    const { scenarioId } = a;
    if (typeof scenarioId !== "string")
      return { success: false, message: "缺少必需参数 scenarioId" };
    return { success: true, message: `已触发场景 ${scenarioId} 的优化计算` };
  },
  compareResults: (a) => {
    const { scenarioId1, scenarioId2 } = a;
    if (typeof scenarioId1 !== "string" || typeof scenarioId2 !== "string")
      return { success: false, message: "缺少必需参数 scenarioId1 / scenarioId2" };
    return { success: true, message: `已对比 ${scenarioId1} 与 ${scenarioId2} 的优化结果` };
  },
  explainResult: (a) => {
    const { scenarioId } = a;
    if (typeof scenarioId !== "string")
      return { success: false, message: "缺少必需参数 scenarioId" };
    return { success: true, message: `已解读场景 ${scenarioId} 的优化结果` };
  },
  diagnoseInfeasibility: (a) => {
    const { scenarioId } = a;
    if (typeof scenarioId !== "string")
      return { success: false, message: "缺少必需参数 scenarioId" };
    return { success: true, message: `已诊断场景 ${scenarioId} 的不可行性` };
  },
  suggestImprovement: (a) => {
    const { scenarioId } = a;
    if (typeof scenarioId !== "string")
      return { success: false, message: "缺少必需参数 scenarioId" };
    return { success: true, message: `已为场景 ${scenarioId} 生成改进建议` };
  },
};

function loadMessages(scenarioId: string): Message[] {
  if (typeof window === "undefined") return [];
  try {
    const raw = window.localStorage.getItem(`llm-chat-${scenarioId}`);
    return raw ? (JSON.parse(raw) as Message[]) : [];
  } catch {
    return [];
  }
}

function saveMessages(scenarioId: string, messages: Message[]) {
  if (typeof window === "undefined") return;
  window.localStorage.setItem(`llm-chat-${scenarioId}`, JSON.stringify(messages));
}

/** A tool call parsed from the LLM response wire format. */
interface ParsedToolCall {
  id: string;
  name: string;
  args: Record<string, unknown>;
}

/**
 * Parse the `tool_calls: unknown[]` returned by the backend.
 *
 * Wire format (confirmed in `orchestration/tests/test_api_llm.py`) is the
 * OpenAI-compatible shape: `{ id, type: "function", function: { name, arguments } }`
 * where `arguments` is a JSON-encoded string. We also accept the simpler
 * `{ id, name, args }` shape as a fallback.
 */
function parseToolCalls(raw: unknown[]): ParsedToolCall[] {
  const out: ParsedToolCall[] = [];
  for (const item of raw) {
    if (typeof item !== "object" || item === null) continue;
    // Cast justified: wire values are `unknown`, narrowed by runtime checks below.
    const obj = item as Record<string, unknown>;

    const fn = obj.function;
    if (typeof fn === "object" && fn !== null) {
      const fobj = fn as Record<string, unknown>;
      const name = typeof fobj.name === "string" ? fobj.name : "";
      let args: Record<string, unknown> = {};
      const rawArgs = fobj.arguments;
      if (typeof rawArgs === "string") {
        try {
          const parsed = JSON.parse(rawArgs);
          if (typeof parsed === "object" && parsed !== null) args = parsed as Record<string, unknown>;
        } catch {
          args = { _raw: rawArgs };
        }
      }
      out.push({ id: typeof obj.id === "string" ? obj.id : "", name, args });
      continue;
    }

    // Fallback: `{ id, name, args }`.
    if (typeof obj.name === "string") {
      const args =
        typeof obj.args === "object" && obj.args !== null
          ? (obj.args as Record<string, unknown>)
          : {};
      out.push({ id: typeof obj.id === "string" ? obj.id : "", name: obj.name, args });
    }
  }
  return out;
}

/** Build the payload for `runLLMChat`, attaching tool-correlation fields for tool messages. */
function toPayload(history: Message[]): Array<{
  role: string;
  content: string;
  tool_call_id?: string;
  name?: string;
}> {
  return history.map((m) => {
    const base: { role: string; content: string; tool_call_id?: string; name?: string } = {
      role: m.role,
      content: m.content,
    };
    if (m.role === "tool") {
      if (m.toolCallId) base.tool_call_id = m.toolCallId;
      if (m.toolCall?.name) base.name = m.toolCall.name;
    }
    return base;
  });
}

export function LLMChat({ scenarioId }: Props) {
  // 懒初始化读取 localStorage（SSR 安全：typeof 检查避免服务端报错）
  const [messages, setMessages] = useState<Message[]>([]);
  const [hydrated, setHydrated] = useState(false);
  useEffect(() => {
    setMessages(loadMessages(scenarioId));
    setHydrated(true);
  }, [scenarioId]);
  const [input, setInput] = useState("");
  const [sending, setSending] = useState(false);
  const [status, setStatus] = useState<string | null>(null);
  const bottomRef = useRef<HTMLDivElement>(null);

  useEffect(() => { bottomRef.current?.scrollIntoView({ behavior: "smooth" }); }, [messages]);
  useEffect(() => { saveMessages(scenarioId, messages); }, [messages, scenarioId]);

  const send = async () => {
    if (!input.trim() || sending) return;
    const userMsg: Message = { role: "user", content: input.trim() };
    let history: Message[] = [...messages, userMsg];
    setMessages(history);
    setInput("");
    setSending(true);
    setStatus("思考中...");

    try {
      const MAX_ROUNDS = 10;
      for (let round = 0; round < MAX_ROUNDS; round++) {
        const data = await runLLMChat(toPayload(history));
        history = [...history, { role: "assistant", content: data.reply ?? "" }];
        setMessages(history);

        const toolCalls = parseToolCalls(data.tool_calls);
        const wantsToolUse =
          (data.finish_reason === "tool_use" || data.finish_reason === "tool_calls") &&
          toolCalls.length > 0;
        if (!wantsToolUse) break;

        setStatus(`执行工具中 (${toolCalls.length})...`);

        // Phase 1: append executing cards so the user sees live progress.
        const executing: Message[] = toolCalls.map((tc) => ({
          role: "tool",
          content: "",
          toolCallId: tc.id,
          toolCall: { name: tc.name, args: tc.args, isExecuting: true },
        }));
        history = [...history, ...executing];
        setMessages(history);

        // Phase 2: resolve each tool and replace the executing cards with results.
        history = history.slice(0, history.length - toolCalls.length);
        for (const tc of toolCalls) {
          const executor = TOOL_EXECUTORS[tc.name];
          let result: ToolResult;
          if (executor) {
            try {
              result = executor(tc.args);
            } catch {
              result = { success: false, message: `工具 ${tc.name} 执行异常` };
            }
          } else {
            result = { success: false, message: `未知工具: ${tc.name}` };
          }
          history = [
            ...history,
            {
              role: "tool",
              content: JSON.stringify(result),
              toolCallId: tc.id,
              toolCall: { name: tc.name, args: tc.args, result, isExecuting: false },
            },
          ];
        }
        setMessages(history);
        // 继续循环，让 LLM 看到 tool 结果后继续（或再次发起 tool 调用）。
      }
    } catch {
      setMessages((prev) => [...prev, { role: "assistant", content: "(LLM 服务不可用)" }]);
    } finally {
      setSending(false);
      setStatus(null);
    }
  };

  const clearChat = () => {
    if (confirm("清空对话历史？")) {
      setMessages([]);
      localStorage.removeItem(`llm-chat-${scenarioId}`);
    }
  };

  /** Rewind: drop everything after this assistant message, keeping its tool-call history. */
  const handleRewind = (index: number) => {
    setMessages((prev) => prev.slice(0, index + 1));
  };

  const roleLabel = (m: Message): string => {
    if (m.role === "user") return "你";
    if (m.role === "assistant") return "助手";
    if (m.role === "tool") return "工具";
    return "系统";
  };

  return (
    <div className="flex flex-col h-full">
      <div className="flex items-center justify-between border-b border-border p-3">
        <span className="text-sm font-semibold text-foreground">LLM 协驾</span>
        <div className="flex gap-2">
          <span className="text-[10px] text-muted">场景: {scenarioId}</span>
          <button onClick={clearChat} className="text-[10px] text-muted hover:text-accent">清空</button>
        </div>
      </div>
      <div className="flex-1 overflow-y-auto p-3 space-y-3">
        {messages.length === 0 && (
          <div className="text-xs text-muted leading-relaxed">
            <p className="mb-1">我是 ThermaNexus 优化助手，可以帮您：</p>
            <ul className="list-disc pl-4 space-y-0.5">
              <li>修改场景参数（热源容量、燃料价格、管段配置）</li>
              <li>触发优化计算并解读结果</li>
              <li>对比不同方案的差异</li>
            </ul>
          </div>
        )}
        {messages.map((m, i) => (
          <div
            key={i}
            className={`text-sm ${m.role === "user" ? "text-accent" : m.role === "assistant" ? "text-muted" : "text-muted"}`}
          >
            {m.role === "tool" ? (
              m.toolCall ? (
                <ToolCallCard
                  toolName={m.toolCall.name}
                  args={m.toolCall.args}
                  result={m.toolCall.result}
                  isExecuting={m.toolCall.isExecuting}
                />
              ) : (
                <div className="whitespace-pre-wrap leading-relaxed">{m.content}</div>
              )
            ) : (
              <>
                <div className="flex items-center justify-between text-[10px] text-muted mb-0.5">
                  <span>{roleLabel(m)}</span>
                  {m.role === "assistant" && (
                    <button
                      onClick={() => handleRewind(i)}
                      className="text-[10px] text-muted hover:text-accent"
                      title="截断此消息之后的消息，从此重新开始"
                    >
                      ↩ 从此重新开始
                    </button>
                  )}
                </div>
                {m.content && (
                  <div className="whitespace-pre-wrap leading-relaxed">{m.content}</div>
                )}
              </>
            )}
          </div>
        ))}
        {sending && (
          <div className="text-xs text-muted animate-pulse">{status ?? "思考中..."}</div>
        )}
        <div ref={bottomRef} />
      </div>
      <div className="border-t border-border p-3">
        <div className="flex gap-2">
          <label htmlFor="llm-input" className="sr-only">消息输入</label>
          <textarea
            id="llm-input"
            value={input}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(); }
            }}
            rows={2}
            className="flex-1 rounded-md border border-border-strong bg-background p-2 text-sm text-foreground resize-none focus:border-accent focus:outline-none"
            placeholder="输入消息..."
            disabled={sending}
          />
          <button
            onClick={send}
            disabled={sending || !input.trim()}
            aria-label="发送消息"
            className="self-end rounded-md bg-accent px-3 py-1.5 text-sm text-on-accent hover:bg-accent disabled:opacity-50 transition-colors"
          >
            发送
          </button>
        </div>
      </div>
    </div>
  );
}
