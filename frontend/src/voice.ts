import { useEffect, useRef, useState } from "react";

const Recognition: any = (window as any).SpeechRecognition ?? (window as any).webkitSpeechRecognition;
export const canListen = Boolean(Recognition);
export const canSpeak = "speechSynthesis" in window;

/** Speech to text with the browser's own engine. `onText` gets the finished sentence. */
export function useListen(lang: string, onText: (text: string) => void, onError: (message: string) => void) {
  const [listening, setListening] = useState(false);
  const active = useRef<any>(null);
  useEffect(() => () => active.current?.abort(), []);
  function toggle() {
    if (listening) return active.current?.stop();
    speechSynthesis?.cancel(); // don't let the mic hear Genie
    const r = new Recognition();
    r.lang = lang;
    r.onresult = (e: any) => onText(e.results[0][0].transcript);
    r.onerror = (e: any) => {
      if (e.error === "not-allowed") onError("Microphone access is blocked. Allow it in your browser to speak.");
      else if (e.error === "no-speech") onError("I didn't hear anything. Try again.");
      else if (e.error !== "aborted") onError(`Voice input failed (${e.error}). You can type instead.`);
    };
    r.onend = () => setListening(false);
    active.current = r;
    r.start();
    setListening(true);
  }
  return { listening, toggle };
}

export function speak(text: string, lang: string) {
  if (!canSpeak || !text) return;
  speechSynthesis.cancel();
  const u = new SpeechSynthesisUtterance(text.replace(/₹\s?(\d+)/g, "$1 rupees").replace(/[*_#`]/g, ""));
  u.lang = lang;
  u.voice = speechSynthesis.getVoices().find((v) => v.lang.replace("_", "-") === lang) ?? null;
  speechSynthesis.speak(u);
}
