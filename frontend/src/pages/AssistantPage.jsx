import React, { useState } from "react";
import {
  AlertTriangle,
  Bot,
  Clock,
  Info,
  MapPin,
  Send,
  Sparkles,
  User,
} from "lucide-react";
import { api } from "../api/client";
import { SectionCard } from "../components/StatusViews";
import { formatTimestamp } from "../utils/formatters";

const QUICK_PROMPTS = [
  "Why is air pollution high here?",
  "What is the current environmental risk?",
  "Which pollutant is dominant?",
  "Is the air quality improving?",
  "What does this alert mean?",
  "What precautions should I take?",
  "Which nearby areas have environmental reports?",
];

export default function AssistantPage({ location, mode, scenario, notify }) {
  const [question, setQuestion] = useState("");
  const [asking, setAsking] = useState(false);
  const [messages, setMessages] = useState([
    {
      role: "assistant",
      text:
        "Hello — I am the EcoPulse Environmental Assistant. Ask me about local air quality, dominant CPCB pollutants, weather dispersion, active alerts, precautions, or nearby citizen hazard reports. Every answer cites available sources, observation timestamps, and distinguishes verified stations, modeled estimates, and unverified citizen reports.",
      mode_label: "grounded_rule_engine",
      sources: [],
      caveats: [],
    },
  ]);

  const sendQuestion = async (rawPrompt) => {
    const clean = String(rawPrompt || question).trim();
    if (clean.length < 2 || asking) return;
    setQuestion("");
    setMessages((prev) => [...prev, { role: "user", text: clean }]);
    setAsking(true);
    try {
      const res = await api.askAssistant({
        question: clean,
        location_name: location.displayName || location.name,
        latitude: location.latitude,
        longitude: location.longitude,
        radius_km: location.radiusKm || 10,
        mode,
        scenario: mode === "demo" ? scenario : undefined,
      });
      setMessages((prev) => [
        ...prev,
        {
          role: "assistant",
          text: res.answer,
          mode_label: res.mode_label,
          is_simulated: res.is_simulated,
          observation_timestamp: res.observation_timestamp,
          sources: res.sources || [],
          caveats: res.caveats || [],
        },
      ]);
    } catch (err) {
      if (notify) notify(err.message, "error");
      setMessages((prev) => [
        ...prev,
        {
          role: "assistant",
          text: `Unable to query grounded environmental data: ${err.message}`,
          caveats: ["Check backend connection and retry."],
          sources: [],
        },
      ]);
    } finally {
      setAsking(false);
    }
  };

  return (
    <div className="space-y-5 animate-fade-in">
      <SectionCard
        title="EcoPulse Environmental AI Assistant"
        icon={Bot}
        subtitle={`Grounded strictly in telemetry & SQLite records for ${location.displayName || location.name} (${location.latitude.toFixed(3)}, ${location.longitude.toFixed(3)} • ${location.radiusKm || 10} km) • Never fabricates readings or treats unverified reports as confirmed`}
        action={
          <span
            className={`rounded-full border px-2.5 py-1 text-[10px] font-bold uppercase ${
              mode === "demo"
                ? "border-amber-400/35 bg-amber-500/15 text-amber-200"
                : "border-emerald-400/35 bg-emerald-500/15 text-emerald-200"
            }`}
          >
            {mode === "demo" ? `Demo (${scenario})` : "Live Grounded Telemetry"}
          </span>
        }
      >
        {/* Quick Prompt Pills */}
        <div className="mb-4 flex flex-wrap gap-2">
          {QUICK_PROMPTS.map((q) => (
            <button
              key={q}
              type="button"
              disabled={asking}
              onClick={() => sendQuestion(q)}
              className="inline-flex items-center gap-1.5 rounded-xl border border-cyan-400/25 bg-cyan-500/10 px-3 py-1.5 text-xs font-medium text-cyan-100 transition hover:bg-cyan-500/20 disabled:opacity-50"
            >
              <Sparkles className="h-3 w-3 text-cyan-300" />
              {q}
            </button>
          ))}
        </div>

        {/* Conversation Thread */}
        <div className="space-y-4 max-h-[480px] overflow-y-auto rounded-2xl border border-emerald-400/15 bg-forest-950/75 p-4">
          {messages.map((msg, idx) => {
            const isUser = msg.role === "user";
            return (
              <div
                key={idx}
                className={`flex gap-3 ${isUser ? "justify-end" : "justify-start"}`}
              >
                {!isUser && (
                  <div className="mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-xl border border-cyan-400/30 bg-cyan-500/15 text-cyan-300">
                    <Bot className="h-4 w-4" />
                  </div>
                )}
                <div
                  className={`max-w-3xl rounded-2xl border px-4 py-3 text-xs leading-relaxed ${
                    isUser
                      ? "border-emerald-400/35 bg-emerald-500/20 text-white"
                      : "border-emerald-400/15 bg-forest-900/90 text-emerald-50"
                  }`}
                >
                  <div className="whitespace-pre-line">{msg.text}</div>

                  {!isUser && msg.observation_timestamp && (
                    <div className="mt-3 flex flex-wrap items-center gap-2 border-t border-emerald-500/15 pt-2 text-[10px] text-emerald-200/70">
                      <span className="inline-flex items-center gap-1 font-mono">
                        <Clock className="h-3 w-3 text-cyan-300" />
                        Observed: {msg.observation_timestamp}
                      </span>
                      <span className="inline-flex items-center gap-1">
                        <MapPin className="h-3 w-3 text-emerald-400" />
                        {location.name}
                      </span>
                      {msg.mode_label && (
                        <span className="rounded-md bg-forest-950 border border-emerald-500/20 px-1.5 py-0.5 font-mono text-[9px] text-cyan-200">
                          {msg.mode_label}
                        </span>
                      )}
                    </div>
                  )}

                  {!isUser && msg.sources && msg.sources.length > 0 && (
                    <div className="mt-2 flex flex-wrap gap-1.5">
                      {msg.sources.map((src, sIdx) => (
                        <span
                          key={sIdx}
                          className="rounded-md border border-emerald-500/20 bg-forest-950/80 px-2 py-0.5 text-[10px] text-emerald-200/80"
                        >
                          {src.name} ({src.type.replace(/_/g, " ")})
                          {src.timestamp && src.timestamp !== "Unavailable"
                            ? ` • ${formatTimestamp(src.timestamp)}`
                            : ""}
                        </span>
                      ))}
                    </div>
                  )}

                  {!isUser && msg.caveats && msg.caveats.length > 0 && (
                    <div className="mt-2 rounded-xl border border-amber-400/25 bg-amber-500/10 p-2 text-[10px] text-amber-200 space-y-0.5">
                      <div className="flex items-center gap-1 font-semibold">
                        <AlertTriangle className="h-3 w-3 text-amber-300" />
                        Data Caveats & Verification Notes:
                      </div>
                      {msg.caveats.map((c, cIdx) => (
                        <div key={cIdx} className="pl-4">
                          • {c}
                        </div>
                      ))}
                    </div>
                  )}
                </div>
                {isUser && (
                  <div className="mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-xl border border-emerald-400/35 bg-emerald-500/15 text-emerald-300">
                    <User className="h-4 w-4" />
                  </div>
                )}
              </div>
            );
          })}
          {asking && (
            <div className="flex items-center gap-2 text-xs text-cyan-200/80 pl-11">
              <Info className="h-3.5 w-3.5 animate-pulse" />
              Querying environmental telemetry, CPCB sub-indices, and citizen reports...
            </div>
          )}
        </div>

        {/* Input Form */}
        <form
          onSubmit={(e) => {
            e.preventDefault();
            sendQuestion();
          }}
          className="mt-4 flex gap-2.5"
        >
          <input
            type="text"
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
            placeholder="Ask about air quality causes, dominant pollutants, alerts, forecasts, or nearby reports..."
            className="flex-1 rounded-xl border border-emerald-400/25 bg-forest-950 px-4 py-2.5 text-xs text-white focus:border-cyan-400 focus:outline-none"
          />
          <button
            type="submit"
            disabled={asking || question.trim().length < 2}
            className="inline-flex items-center gap-2 rounded-xl bg-gradient-to-r from-emerald-500 to-cyan-500 px-5 py-2.5 text-xs font-bold text-forest-950 shadow-glow-emerald hover:brightness-110 disabled:opacity-50"
          >
            <Send className="h-3.5 w-3.5" />
            Ask
          </button>
        </form>
      </SectionCard>
    </div>
  );
}
