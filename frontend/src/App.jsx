import { useEffect, useState } from "react";
import { ShieldCheck, Sparkles } from "lucide-react";

import {
  getDailyLaunchBrief,
  getChatHistoryMessages,
  getDoctor,
  getHealth,
  getModes,
  openBrowserTabs,
  sendChat,
  getProactivePending,
  markProactiveRead,
} from "./api";
import { ChatInput } from "./components/ChatInput";
import { ChatWindow } from "./components/ChatWindow";
import { ControlPanel } from "./components/ControlPanel";
import { JarvisHud } from "./components/JarvisHud";
import { Sidebar } from "./components/Sidebar";
import "./styles.css";


const welcomeMessage = {
  id: "welcome",
  role: "assistant",
  content: "Bonjour Victor. Eva en ligne. Que veux-tu piloter ?",
  localOnly: true,
};

const panelShellMeta = {
  chats: {
    title: "Conversations",
    subtitle: "Historique local des echanges web et Telegram.",
  },
  memory: {
    title: "Memoire locale",
    subtitle: "Souvenirs, profil et contexte Obsidian disponibles pour Eva.",
  },
  screen: {
    title: "Vision ecran",
    subtitle: "Lecture locale des pixels et actions guidees sur le PC.",
  },
  tools: {
    title: "Tools",
    subtitle: "Capacites locales, permissions et limites operationnelles.",
  },
  skills: {
    title: "Skills",
    subtitle: "Savoir-faire specialises qu'Eva peut choisir selon la demande.",
  },
  roles: {
    title: "Roles",
    subtitle: "Command deck interne pour choisir la bonne posture.",
  },
  heartbeat: {
    title: "Heartbeat",
    subtitle: "Automatisations locales et jobs planifies.",
  },
  curiosity: {
    title: "Curiosity",
    subtitle: "Lecture publique autonome pour enrichir la memoire Eva.",
  },
  gmail: {
    title: "Gmail",
    subtitle: "Inbox, brouillons, tri et reponses encadrees.",
  },
  linkedin: {
    title: "LinkedIn",
    subtitle: "Preparation de posts, veille et actions navigateur locales.",
  },
  projects: {
    title: "Projets",
    subtitle: "Workspaces connus et contexte de code.",
  },
  brief: {
    title: "Smart Brief",
    subtitle: "Veille quotidienne filtree pour Victor et DreamLense.",
  },
  projectFactory: {
    title: "Project Factory",
    subtitle: "Idee -> workspace -> repo -> prompt de production.",
  },
  jobs: {
    title: "Jobs autonomes",
    subtitle: "Queue locale, checkpoints et reprise apres interruption.",
  },
  actions: {
    title: "Actions",
    subtitle: "Journal des operations sensibles et executions locales.",
  },
  reinforcement: {
    title: "Rewards",
    subtitle: "Bonus/malus locaux qui guident les prochaines decisions d'Eva.",
  },
  ollama: {
    title: "Ollama",
    subtitle: "Moteur IA local et modeles gratuits.",
  },
  doctor: {
    title: "Doctor",
    subtitle: "Diagnostic local de la stack Eva.",
  },
};

const EVA_VOICE_PROFILE = {
  preferredNames: [
    "Microsoft Ryan",
    "Microsoft George",
    "Microsoft Guy",
    "Microsoft Henri",
    "Microsoft Claude",
    "Google UK English Male",
    "Google français",
    "Google francais",
    "Daniel",
    "Arthur",
    "Thomas",
    "Oliver",
  ],
  avoidedNames: ["zira", "hazel", "susan", "samantha", "hortense", "julie"],
  rate: 0.9,
  pitch: 0.72,
  volume: 0.95,
};


function scoreEvaVoice(voice) {
  const name = voice.name.toLowerCase();
  const lang = voice.lang.toLowerCase();
  let score = 0;

  EVA_VOICE_PROFILE.preferredNames.forEach((preferredName, index) => {
    if (name.includes(preferredName.toLowerCase())) {
      score += 100 - index;
    }
  });

  if (lang.startsWith("en-gb")) score += 38;
  if (lang.startsWith("en")) score += 24;
  if (lang.startsWith("fr")) score += 18;
  if (name.includes("male") || name.includes("guy") || name.includes("ryan")) score += 18;
  if (voice.localService) score += 8;

  EVA_VOICE_PROFILE.avoidedNames.forEach((avoidedName) => {
    if (name.includes(avoidedName)) {
      score -= 80;
    }
  });

  return score;
}


function chooseEvaVoice() {
  if (typeof window === "undefined" || !window.speechSynthesis) return null;

  const voices = window.speechSynthesis.getVoices();
  if (!voices.length) return null;

  return [...voices].sort((a, b) => scoreEvaVoice(b) - scoreEvaVoice(a))[0] || null;
}


function createDailyBriefMessage(payload) {
  const brief = payload.brief || {};
  const instagram = payload.instagram || {};
  const instagramLine = instagram.enabled
    ? `\n\nInstagram: ${instagram.summary || "check public effectue."}\n${instagram.limits || ""}`
    : "\n\nInstagram: pas encore configure en lecture publique.";
  const staleLine = payload.stale ? "Brief base sur le dernier brief disponible.\n\n" : "";

  return {
    id: `daily-${payload.date || Date.now()}`,
    role: "assistant",
    content: `${staleLine}${brief.content || "Je n'ai pas encore de brief disponible."}${instagramLine}`,
    briefItems: payload.visual_items || [],
    suggestedTabs: payload.suggested_tabs || [],
    instagram,
    localOnly: true,
  };
}

function createMessage(role, content, extras = {}) {
  return {
    id: crypto.randomUUID ? crypto.randomUUID() : `${Date.now()}-${Math.random()}`,
    role,
    content,
    ...extras,
  };
}

export default function App() {
  const [messages, setMessages] = useState([welcomeMessage]);
  const [sessionId, setSessionId] = useState(() => {
    if (typeof window === "undefined") return "";
    return window.localStorage.getItem("evaChatSessionId") || "";
  });
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [voiceReplies, setVoiceReplies] = useState(() => {
    if (typeof window === "undefined") return true;
    return window.localStorage.getItem("evaVoiceReplies") !== "false";
  });
  const [mode, setMode] = useState("chat");
  const [activePanel, setActivePanel] = useState("chat");
  const [modes, setModes] = useState([]);
  const [doctor, setDoctor] = useState({
    status: "checking",
    summary: "Diagnostic en cours",
    checks: [],
  });
  const [backendStatus, setBackendStatus] = useState({
    state: "checking",
    model: "",
  });

  // Reconnexion automatique: si le backend n'etait pas encore pret au chargement
  // (il demarre souvent apres l'interface), on reverifie toutes les 3 s, puis on
  // recharge les modes et le diagnostic des qu'il repond.
  useEffect(() => {
    if (backendStatus.state === "ready") return undefined;
    let cancelled = false;
    const timer = window.setInterval(() => {
      getHealth()
        .then((health) => {
          if (cancelled) return;
          setBackendStatus({ state: "ready", model: health.model });
          getModes()
            .then((availableModes) => {
              if (!cancelled) setModes(availableModes);
            })
            .catch(() => {});
          getDoctor()
            .then((diagnostic) => {
              if (!cancelled) setDoctor(diagnostic);
            })
            .catch(() => {});
        })
        .catch(() => {});
    }, 3000);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, [backendStatus.state]);

  useEffect(() => {
    let cancelled = false;

    getHealth()
      .then((health) => {
        if (!cancelled) {
          setBackendStatus({
            state: "ready",
            model: health.model,
          });
        }
      })
      .catch(() => {
        if (!cancelled) {
          setBackendStatus({
            state: "offline",
            model: "",
          });
        }
      });

    getModes()
      .then((availableModes) => {
        if (!cancelled) {
          setModes(availableModes);
        }
      })
      .catch(() => {
        if (!cancelled) {
          setModes([]);
        }
      });

    getDoctor()
      .then((diagnostic) => {
        if (!cancelled) {
          setDoctor(diagnostic);
        }
      })
      .catch(() => {
        if (!cancelled) {
          setDoctor({
            status: "error",
            summary: "Doctor indisponible",
            checks: [],
          });
        }
      });

    getDailyLaunchBrief()
      .then((payload) => {
        if (cancelled || !payload?.should_show || !payload.brief) {
          return;
        }

        setMessages((currentMessages) => [
          ...currentMessages,
          createDailyBriefMessage(payload),
        ]);
        speakEva(`Voici ton brief du jour. ${payload.brief.content || ""}`);

        if (payload.auto_open_tabs && Array.isArray(payload.suggested_tabs)) {
          const urls = payload.suggested_tabs
            .slice(0, 3)
            .map((tab) => tab?.url)
            .filter(Boolean);
          if (urls.length) {
            openBrowserTabs(urls).catch(() => {
              urls.forEach((url, index) => {
                window.setTimeout(() => {
                  window.open(url, "_blank", "noopener,noreferrer");
                }, 450 * (index + 1));
              });
            });
          }
        }
      })
      .catch(() => {
        // Le brief du jour ne doit pas bloquer le chat si une source RSS ne repond pas.
      });

    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    window.localStorage.setItem("evaVoiceReplies", String(voiceReplies));
  }, [voiceReplies]);

  // Polling proactif : Eva pousse des messages sans que tu aies rien demande
  useEffect(() => {
    if (backendStatus.state !== "ready") return undefined;

    const POLL_INTERVAL_MS = 30_000;
    const KIND_EMOJI = {
      brief: "📰",
      gmail: "📧",
      calendar: "📅",
      info: "🔔",
    };

    const poll = async () => {
      try {
        const data = await getProactivePending(10);
        const msgs = data?.messages;
        if (!Array.isArray(msgs) || msgs.length === 0) return;

        const newMessages = msgs.map((msg) => ({
          id: `proactive-${msg.id}`,
          role: "assistant",
          content: msg.content,
          proactive: true,
          proactiveSource: msg.source,
          proactiveKind: msg.kind,
          emoji: KIND_EMOJI[msg.kind] || "🔔",
        }));

        setMessages((prev) => [...prev, ...newMessages]);

        // Lire le premier message proactif a voix haute
        if (newMessages.length > 0) {
          const firstText = newMessages[0].content.replace(/\*\*/g, "").slice(0, 300);
          speakEva(firstText);
        }

        await markProactiveRead(msgs.map((m) => m.id));
      } catch {
        // Ne pas bloquer si le backend est temporairement indisponible
      }
    };

    // Premier check immediat puis toutes les 30s
    poll();
    const interval = setInterval(poll, POLL_INTERVAL_MS);
    return () => clearInterval(interval);
  }, [backendStatus.state, voiceReplies]);

  useEffect(() => {
    if (typeof window === "undefined" || !window.speechSynthesis) return undefined;

    const loadVoices = () => {
      window.speechSynthesis.getVoices();
    };

    loadVoices();
    window.speechSynthesis.onvoiceschanged = loadVoices;

    return () => {
      if (window.speechSynthesis.onvoiceschanged === loadVoices) {
        window.speechSynthesis.onvoiceschanged = null;
      }
    };
  }, []);

  function speakEva(text) {
    if (!voiceReplies || typeof window === "undefined" || !window.speechSynthesis) {
      return;
    }

    const cleanText = text
      .replace(/\s+/g, " ")
      .replace(/https?:\/\/\S+/g, "")
      .trim()
      .slice(0, 900);

    if (!cleanText) return;

    window.speechSynthesis.cancel();
    const utterance = new SpeechSynthesisUtterance(cleanText);
    const voice = chooseEvaVoice();
    if (voice) {
      utterance.voice = voice;
      utterance.lang = voice.lang || "fr-FR";
    } else {
      utterance.lang = "fr-FR";
    }
    utterance.rate = EVA_VOICE_PROFILE.rate;
    utterance.pitch = EVA_VOICE_PROFILE.pitch;
    utterance.volume = EVA_VOICE_PROFILE.volume;
    window.speechSynthesis.speak(utterance);
  }

  async function handleSend(text) {
    const cleanText = text.trim();
    if (!cleanText || loading) return;

    setActivePanel("chat");

    const userMessage = createMessage("user", cleanText);
    const nextMessages = [...messages, userMessage];

    setMessages(nextMessages);
    setLoading(true);
    setError("");

    try {
      const conversation = nextMessages
        .filter((message) => !message.localOnly)
        .map(({ role, content }) => ({ role, content }));

      const response = await sendChat(conversation, mode, sessionId);
      const assistantMessage = response.message;
      if (response.session_id) {
        setSessionId(response.session_id);
        window.localStorage.setItem("evaChatSessionId", response.session_id);
      }
      setMessages((currentMessages) => [
        ...currentMessages,
        createMessage("assistant", assistantMessage.content, {
          webPreview: assistantMessage.web_preview || assistantMessage.webPreview || null,
          cognitiveTrace: assistantMessage.cognitive_trace || assistantMessage.cognitiveTrace || null,
          cards: assistantMessage.cards || null,
        }),
      ]);
      speakEva(assistantMessage.content);
      setBackendStatus((current) => ({
        state: "ready",
        model: current.model,
      }));
    } catch (requestError) {
      setError(requestError.message);
      setBackendStatus((current) => ({
        state: "offline",
        model: current.model,
      }));
    } finally {
      setLoading(false);
    }
  }

  async function handleLoadChatSession(nextSessionId) {
    if (!nextSessionId) return;
    setLoading(true);
    setError("");

    try {
      const payload = await getChatHistoryMessages(nextSessionId);
      const loadedMessages = (payload.messages || [])
        .filter((message) => message.role === "user" || message.role === "assistant")
        .map((message) => ({
          id: `history-${message.id}`,
          role: message.role,
          content: message.content,
        }));

      setSessionId(nextSessionId);
      window.localStorage.setItem("evaChatSessionId", nextSessionId);
      setMessages(loadedMessages.length ? loadedMessages : [welcomeMessage]);
      setActivePanel("chat");
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setLoading(false);
    }
  }

  function handleReset() {
    setMessages([welcomeMessage]);
    setSessionId("");
    window.localStorage.removeItem("evaChatSessionId");
    setError("");
    setActivePanel("chat");
  }

  function handleQuickPrompt(prompt) {
    setActivePanel("chat");
    handleSend(prompt);
  }

  const currentMode = modes.find((item) => item.name === mode);
  const isChatPanel = activePanel === "chat";
  const panelMeta = panelShellMeta[activePanel] || panelShellMeta.doctor;
  const shellEyebrow = isChatPanel ? "Eva local core" : "Eva control core";
  const shellTitle = isChatPanel
    ? currentMode
      ? `Mode ${currentMode.label}`
      : "Assistant personnel"
    : panelMeta.title;
  const shellSubtitle = isChatPanel
    ? currentMode?.description || "Conversation locale avec Eva."
    : panelMeta.subtitle;

  return (
    <main className="app-shell">
      <Sidebar
        status={backendStatus}
        doctor={doctor}
        modes={modes}
        activeMode={mode}
        activePanel={activePanel}
        onModeChange={setMode}
        onPanelChange={setActivePanel}
        onReset={handleReset}
      />

      <section
        className={`chat-shell ${isChatPanel ? "chat-mode" : "panel-mode"}`}
        aria-label="Conversation avec Eva"
      >
        <JarvisHud
          status={backendStatus}
          doctor={doctor}
          loading={loading}
          currentMode={currentMode}
          messages={messages}
          variant={isChatPanel ? "chat" : "panel"}
        />

        <header className={`desktop-header ${isChatPanel ? "chat-header" : "panel-header"}`}>
          <div className="desktop-header-copy">
            <span className="eyebrow">{shellEyebrow}</span>
            <h2>{shellTitle}</h2>
            <p>{shellSubtitle}</p>
          </div>
          <div className="desktop-status">
            <ShieldCheck size={16} aria-hidden="true" />
            <span>{backendStatus.state === "ready" ? "Ollama connecte" : "Connexion Ollama"}</span>
            {backendStatus.model && <span className="model-pill">{backendStatus.model}</span>}
          </div>
        </header>

        <header className="mobile-header">
          <div>
            <div className="mobile-brand">
              <Sparkles size={18} aria-hidden="true" />
              Eva
            </div>
            <p>{isChatPanel ? (currentMode ? `Mode ${currentMode.label}` : backendStatus.state === "ready" ? "Connectee en local" : "Connexion locale") : shellTitle}</p>
          </div>
          <span className={`status-dot ${backendStatus.state}`} />
        </header>

        {isChatPanel ? (
          <ChatWindow
            messages={messages}
            loading={loading}
            error={error}
            status={backendStatus}
            onStarterSelect={handleSend}
          />
        ) : (
          <ControlPanel
            panel={activePanel}
            doctor={doctor}
            onPrompt={handleQuickPrompt}
            onLoadChatSession={handleLoadChatSession}
          />
        )}

        {isChatPanel && (
          <ChatInput
            onSend={handleSend}
            disabled={loading}
            voiceReplies={voiceReplies}
            onVoiceRepliesChange={setVoiceReplies}
          />
        )}
      </section>
    </main>
  );
}
