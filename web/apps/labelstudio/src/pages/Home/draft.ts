export const tasks = [
  { title: "Классификация", min: 1, max: 5, widths: [16, 32, 64, 128], unit: "Слой" },
  { title: "Детекция", min: 1, max: 4, widths: [16, 32, 64, 128], unit: "Блок" },
  { title: "Сегментация", min: 2, max: 4, widths: [16, 32, 64], unit: "Блок" },
];
export const activations = ["ReLU", "Tanh", "Sigmoid"];
export type Draft = { schema_version?: number; size?: number; task: number; widths: number[]; activation: string; epochs: number };

export function initialDraft(task = 0): Draft {
  return { schema_version: 1, task, widths: [16, 32], activation: "ReLU", epochs: 10 };
}

export function validDraft(value: Draft) {
  const task = tasks[value?.task];
  return Boolean(task && (value.schema_version === undefined || value.schema_version === 1) && (value.size === undefined || (value.task !== 0 && [48, 64, 96].includes(value.size))) && Number.isInteger(value.task) && Array.isArray(value.widths) &&
    value.widths.length >= task.min && value.widths.length <= task.max &&
    value.widths.every((width) => task.widths.includes(width)) &&
    activations.includes(value.activation) && Number.isSafeInteger(value.epochs) && value.epochs > 0 && value.epochs <= 50);
}

export function readDraft(key: string) {
  try {
    const value = JSON.parse(localStorage.getItem(key) ?? "null");
    if (validDraft(value)) return value as Draft;
  } catch {
    // Storage can be disabled or contain a draft from an earlier version.
  }
  return initialDraft();
}
