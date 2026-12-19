// The record of the MPs a party nominated (api/parties.py).
import { json } from "./client";
import type { components } from "./schema";

type Schemas = components["schemas"];
export type PartyVoting = Schemas["PartyVoting"];
export type RollCall = Schemas["RollCall"];
export type Pairs = Schemas["Pairs"];
export type Pair = Schemas["Pair"];
export type PartyActivity = Schemas["PartyActivity"];
export type Activity = Schemas["Activity"];
export type PartyHistory = Schemas["PartyHistory"];
export type Mandate = Schemas["Mandate"];
export type Coverage = Schemas["Coverage"];
export type Turn = Schemas["Turn"];
export type Post = Schemas["Post"];
export type MembersProjects = Schemas["MembersProjects"];

export type Query = Record<string, string | number | boolean | null | undefined>;

/** An address of the API; empty parameters are left out. */
export function apiUrl(path: string, query: Query = {}): string {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(query))
    if (value !== null && value !== undefined && value !== "") params.set(key, String(value));
  const text = params.toString();
  return `/api/${path}${text ? `?${text}` : ""}`;
}

export async function load<T>(url: string, signal?: AbortSignal): Promise<T> {
  return json<T>(await fetch(url, { signal }));
}
