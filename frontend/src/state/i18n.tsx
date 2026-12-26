import React, { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";

const LOCALE_SESSION_KEY = "rsi_ui_locale";

export type UiLocale = "en" | "zh";

function readLocaleFromSession(): UiLocale {
  if (typeof window === "undefined") {
    return "en";
  }
  try {
    const saved = window.sessionStorage.getItem(LOCALE_SESSION_KEY);
    return saved === "zh" ? "zh" : "en";
  } catch {
    return "en";
  }
}

function writeLocaleToSession(locale: UiLocale): void {
  if (typeof window === "undefined") {
    return;
  }
  try {
    window.sessionStorage.setItem(LOCALE_SESSION_KEY, locale);
  } catch {
    // ignore storage errors
  }
}

export interface LocaleContextValue {
  locale: UiLocale;
  setLocale: (locale: UiLocale) => void;
  toggleLocale: () => void;
  t: (en: string, zh: string) => string;
}

const LocaleContext = createContext<LocaleContextValue | null>(null);

export function LocaleProvider({
  children,
}: {
  children: React.ReactNode;
}): React.JSX.Element {
  const [locale, setLocaleState] = useState<UiLocale>(() => readLocaleFromSession());

  useEffect(() => {
    document.documentElement.setAttribute("lang", locale === "zh" ? "zh-CN" : "en");
    writeLocaleToSession(locale);
  }, [locale]);

  const setLocale = useCallback((next: UiLocale) => {
    setLocaleState(next);
  }, []);

  const toggleLocale = useCallback(() => {
    setLocaleState((prev) => (prev === "en" ? "zh" : "en"));
  }, []);

  const t = useCallback(
    (en: string, zh: string): string => (locale === "zh" ? zh : en),
    [locale]
  );

  const value = useMemo<LocaleContextValue>(
    () => ({ locale, setLocale, toggleLocale, t }),
    [locale, setLocale, toggleLocale, t]
  );

  return <LocaleContext.Provider value={value}>{children}</LocaleContext.Provider>;
}

export function useLocale(): LocaleContextValue {
  const ctx = useContext(LocaleContext);
  if (!ctx) {
    throw new Error("useLocale must be used inside LocaleProvider");
  }
  return ctx;
}
