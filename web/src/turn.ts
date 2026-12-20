// A turn as the page holds it, built from a stored turn or from its stream.
import type { Source, StoredTurn, TurnEvent, Usage } from "./api/client";

export type ProcessEvent = StoredTurn["events"][number];

// Why a turn has no answer, said in the interface's language: the server's
// failure, a stream cut off, or a question the server would not take.
export type TurnError = "failed" | "cutOff" | "rejected" | Refusal;

// What the API's limits answer before a turn starts (api/limits.py).
export type Refusal = "tooMany" | "conversationFull" | "dailyLimit" | "busy" | "tooBusy" | "signIn";
const REFUSALS: Record<string, Refusal> = {
  too_many_questions: "tooMany",
  conversation_full: "conversationFull",
  daily_limit: "dailyLimit",
  busy: "busy",
  too_busy: "tooBusy",
  sign_in: "signIn",
};

/** A limit's refusal from its code, or null for any other failure. */
export function refusal(detail: string): Refusal | null {
  return REFUSALS[detail] ?? null;
}

export interface Turn {
  id: string | null;
  question: string;
  events: ProcessEvent[]; // how it searched; previews are not kept
  preview: string; // the checked answer so far, while it is written
  answer: string | null;
  usage: Usage | null;
  sources: Source[];
  error: TurnError | null;
  pending: boolean;
}

export function asked(question: string): Turn {
  return {
    id: null,
    question,
    events: [],
    preview: "",
    answer: null,
    usage: null,
    sources: [],
    error: null,
    pending: true,
  };
}

export function stored(turn: StoredTurn): Turn {
  return {
    id: turn.id,
    question: turn.question,
    events: turn.events,
    preview: "",
    answer: turn.error ? null : turn.answer,
    usage: turn.usage ?? null,
    sources: turn.sources,
    error: turn.error ? "failed" : null,
    pending: false,
  };
}

/** The turn after one more event of its stream. */
export function apply(turn: Turn, event: TurnEvent): Turn {
  switch (event.type) {
    case "turn":
      return { ...turn, id: event.id };
    case "preview": // replaces the last preview; "" clears it
      return { ...turn, preview: event.text };
    case "answer":
      return { ...turn, answer: event.text, usage: event.usage, preview: "" };
    case "sources":
      return { ...turn, sources: event.items, pending: false };
    case "error":
      return { ...turn, error: "failed", preview: "", pending: false };
    default:
      return { ...turn, events: [...turn.events, event] };
  }
}
