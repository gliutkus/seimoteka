import { createContext, type ReactNode, useContext, useEffect, useState } from "react";
import { happened } from "./track";
import { LABELS, type Labels, type Lang } from "./labels";

// The interface language: the one chosen before on this browser, else Lithuanian
// for a browser that asks for it, else English. Storage can be blocked (private
// windows), so every use of it is allowed to fail.
function initial(): Lang {
  try {
    const saved = window.localStorage.getItem("lang");
    if (saved === "lt" || saved === "en") return saved;
  } catch {
    // no storage: fall through
  }
  return navigator.languages.some((l) => l.toLowerCase().startsWith("lt")) ? "lt" : "en";
}

interface LangState {
  lang: Lang;
  t: Labels;
  setLang: (lang: Lang) => void;
}

const LangContext = createContext<LangState>({ lang: "lt", t: LABELS.lt, setLang: () => {} });

export function LangProvider({ children }: { children: ReactNode }) {
  const [lang, setLangState] = useState<Lang>(initial);
  useEffect(() => {
    document.documentElement.lang = lang;
  }, [lang]);
  const setLang = (next: Lang) => {
    setLangState(next);
    try {
      window.localStorage.setItem("lang", next);
    } catch {
      // the choice lasts for this page only
    }
  };
  return <LangContext.Provider value={{ lang, t: LABELS[lang], setLang }}>{children}</LangContext.Provider>;
}

export const useLang = () => useContext(LangContext);

export function LanguageSwitch() {
  const { lang, t, setLang } = useLang();
  return (
    <button
      type="button"
      onClick={() => {
        const next = lang === "lt" ? "en" : "lt";
        setLang(next);
        happened("action", `language_${next}`);
      }}
      lang={lang === "lt" ? "en" : "lt"}
      title={t.text.languageLabel}
      className="language-switch"
    >
      <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" aria-hidden="true">
        <circle cx="12" cy="12" r="9.5" />
        <ellipse cx="12" cy="12" rx="4" ry="9.5" />
        <path d="M3 12h18" />
      </svg>
      {t.text.language}
    </button>
  );
}

export function usageLine(t: Labels, usage: { model_calls: number; input_tokens: number; output_tokens: number; cost_usd: number }) {
  const n = (x: number) => x.toLocaleString(t.locale);
  return t.usage(usage.model_calls, n(usage.input_tokens), n(usage.output_tokens), usage.cost_usd.toFixed(4));
}
