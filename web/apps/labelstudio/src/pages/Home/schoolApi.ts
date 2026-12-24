import type { Draft } from "./draft";

export type Role = "admin" | "teacher" | "student";
export type Person = { id: number; email: string; role: Role };
export type Group = { id: number; title: string; students: number[] };
export type Progress = { id: number; email: string; done: number; runs: number; last?: string };
export type Course = Group & {
  kind: number; labels: string[]; description: string; groups: number[];
  tasks: number[]; done: number; channels: number; blocks: number; epochs: number;
  smallSample: number; imbalance: number;
  metadata?: { owner: string | null; createdAt: string; editedAt: string | null; editedBy: string | null };
  archived: boolean; template: Draft; progress?: Progress[];
};
export type Dashboard = {
  role: Role; email: string; projects: Course[]; groups: Group[]; people: Person[]; online?: boolean;
  events?: { action: string; actor__email: string; created: string; details: Record<string, string> }[];
};
export type Save = (data: object) => Promise<boolean>;

export async function schoolApi<T>(suffix = "", data?: object): Promise<T> {
  const token = document.querySelector<HTMLInputElement>("input[name=csrfmiddlewaretoken]")?.value ?? "";
  const form = data instanceof FormData;
  const response = await fetch("/visionlab/school/" + suffix, data ? {
    method: "POST",
    headers: { "X-CSRFToken": token, ...(form ? {} : { "Content-Type": "application/json" }) },
    body: form ? data : JSON.stringify(data),
  } : {});
  const result = await response.json().catch(() => null);
  if (!response.ok || !result) throw new Error(result?.error ?? "Проверьте доступ и обновите страницу.");
  return result;
}
