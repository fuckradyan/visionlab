import { useQuery } from "@tanstack/react-query";
import { useRef, useState } from "react";
import type { Course, Save } from "./schoolApi";
import { QualityReport, useQuality } from "./DatasetPanel";
import { TestExamples } from "./TestExamples";
import { Prediction } from "./Prediction";
import { tasks, validDraft, type Draft } from "./draft";

const metric = (r: Run) => ["Accuracy", r.metricVersion ? "mAP@0,5" : "F1 при IoU ≥ 0,5", "mIoU без фона"][r.config.task];
const secondaryName = (r: Run) => r.config.task === 1 ? "Recall" : "Dice";
const imageSize = (r: Run) => r.config.task ? r.config.size ?? 48 : 32;
const requirements = [
  "Одна метка Choices на изображение, от 2 до 20 классов.",
  "Рамки RectangleLabels без поворота, от 1 до 20 классов.",
  "Полигоны PolygonLabels без поворота, от 1 до 20 классов. Маски кистью пока не поддерживаются.",
];

const states = {
  queued: "В очереди", preparing: "Подготовка", running: "Обучение", stopping: "Остановка", done: "Завершено", cancelled: "Остановлено", failed: "Ошибка",
};
type Run = {
  id: string;
  started: number;
  createdAt?: number;
  trainingStartedAt?: number;
  finished?: number;
  durationSeconds?: number;
  appRevision?: string;
  config: Draft & { source: "demo" | "project" };
  state: keyof typeof states;
  error?: string;
  sizes?: { train: number; validation: number; test: number };
  classes?: string[];
  metrics: { epoch: number; loss: number; trainLoss?: number; accuracy: number; secondary?: number | null }[];
  metricVersion?: string;
  dimensions?: { input: number[]; output: number[] };
  environment?: { python: string; numpy: string; pillow: string; device: string; threads: number };
  artifact?: { size: number; sha256: string };
  torchVersion?: string;
  trainerSha256?: string;
  training?: { optimizer: string; lr: number; batchSize: number; seed: number };
  secondary?: number | null;
  examples?: boolean;
  best?: number;
  testAccuracy?: number;
  testLoss?: number;
  offline?: boolean;
  attempt?: number;
  maxAttempts?: number;
  warnings?: string[];
  events?: { actor?: keyof typeof actors; state: keyof typeof states | "interrupted"; at: number; attempt?: number; timeoutSeconds?: number; reason?: keyof typeof reasons }[];
  dataset?: { version: string; seed: number; counts: Record<string, { train: number; validation: number; test: number }> };
};

async function request(url: string, data?: object, key?: string): Promise<Run[]> {
  const token = document.querySelector<HTMLInputElement>("input[name=csrfmiddlewaretoken]")?.value;
  const response = await fetch(url, data ? {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-CSRFToken": token ?? "", ...(key ? { "Idempotency-Key": key } : {}) },
    body: JSON.stringify(data),
  } : {});
  if (!response.headers.get("content-type")?.includes("application/json")) {
    throw new Error("Сервис недоступен. Обновите страницу и проверьте вход в аккаунт.");
  }
  const result = await response.json();
  if (!response.ok) throw new Error(result.error ?? "Не удалось получить эксперименты.");
  return result.runs;
}

const percent = (n: number) => (n * 100).toFixed(1) + "%";
const sourceName = (run: Run) => run.config.source === "demo" ? "Демонабор" : "Проект";
const active = (run?: Run) => !!run && ["queued", "preparing", "running", "stopping"].includes(run.state);

const date = (seconds: number) => new Date(seconds * 1000).toLocaleString("ru-RU");

const actors = { user: "Пользователь", scheduler: "Диспетчер", trainer: "Сервис обучения" };
const reasons = {
  submitted: "Запрошено обучение.",
  claimed: "Выделен свободный обработчик.",
  prepared: "Данные и модель подготовлены.",
  completed: "Результаты сохранены.",
  cancelled: "Остановка подтверждена.",
  progress_timeout: "Превышено время ожидания прогресса.",
  worker_lost: "Процесс обучения прервался.",
  retry: "Задание вернулось в очередь для повторного запуска.",
  attempts_exhausted: "Лимит попыток исчерпан.",
  cancel_requested: "Получен запрос на остановку.",
  training_error: "Во время обучения произошла ошибка.",
};

function TrainingHistory({ run }: { run: Run }) {
  return <details className="vl-report vl-history">
    <summary>История обучения</summary>
    <p>Создано · {date(run.createdAt ?? run.started)}</p>
    {run.trainingStartedAt != null && <p>Начало обучения · {date(run.trainingStartedAt)}</p>}
    {run.finished != null && <p>Завершение · {date(run.finished)}</p>}
    {run.durationSeconds != null && <p>Время обучения за завершённые попытки · {run.durationSeconds.toLocaleString("ru-RU")} с</p>}
    {run.appRevision && <p>Версия приложения · <code>{run.appRevision.slice(0, 12)}</code></p>}
    {run.events?.length ? <ol>
      {run.events.map(({ state, at, attempt, actor, reason, timeoutSeconds }, index) => (
        <li key={index} data-state={state}>
          <div className="vl-history-row">
            <strong>{state === "interrupted" ? "Запуск прерван" : states[state]}</strong>
            {attempt != null && attempt > 0 && state !== "queued" && <span>Попытка №{attempt}</span>}
            <span>{actor ? actors[actor] : "Инициатор не записан"}</span>
            <time dateTime={new Date(at * 1000).toISOString()}>{date(at)}</time>
          </div>
          {reason && reasons[reason] && <div className="vl-history-note">
            {reason === "progress_timeout" && timeoutSeconds
              ? `За ${timeoutSeconds} с не было прогресса. Система остановила попытку.`
              : reasons[reason]}
          </div>}
        </li>
      ))}
    </ol> : <p>Для этого запуска история не сохранилась.</p>}
  </details>;
}

function Dataset({ run }: { run: Run }) {
  const data = run.dataset;
  if (!data) return null;
  const counts = Object.entries(data.counts);
  const totals = counts.map(([, c]) => c.train + c.validation + c.test);
  return <details className="vl-report">
    <summary>Состав и качество данных · версия {data.version.slice(0, 12)}</summary>
    <p>Seed разбиения — {data.seed}. В таблице указано число изображений с каждым классом.
      Одно изображение может содержать несколько классов.</p>
    <table><thead><tr><th>Класс</th><th>Обучение</th><th>Валидация</th><th>Тест</th></tr></thead>
      <tbody>{counts.map(([name, c]) => <tr key={name}><th scope="row">{name}</th>
        <td>{c.train}</td><td>{c.validation}</td><td>{c.test}</td></tr>)}</tbody>
    </table>
    {run.warnings?.map(w => <p key={w}>{w}</p>)}
    {!run.warnings && Math.max(...totals) > 3 * Math.min(...totals) && <p>Дисбаланс классов превышает 3 к 1. Добавьте примеры редких классов.</p>}
    {counts.some(([, c]) => !c.test || !c.train || !c.validation) && <p>Некоторые классы отсутствуют в одной из выборок.</p>}
    {(run.sizes?.test ?? 0) < 10 && <p>В тесте меньше 10 изображений. Результат может сильно зависеть от отдельных примеров.</p>}
  </details>;
}

function Compare({ run, runs }: { run: Run; runs: Run[] }) {
  const [id, setId] = useState("");
  const others = runs.filter(r => r.id !== run.id && r.state === "done" && r.config.task === run.config.task);
  const other = others.find(r => r.id === id);
  if (!others.length) return <p>Для сравнения завершите ещё один эксперимент с тем же типом задачи.</p>;
  const compatible = !!other && !!run.dataset?.version && run.dataset.version === other.dataset?.version &&
    !!run.metricVersion && run.metricVersion === other.metricVersion && run.dataset.seed === other.dataset?.seed && imageSize(run) === imageSize(other);
  const rows: [string, (r: Run) => string][] = [
    ["Запуск", r => date(r.started)], ["Источник", sourceName],
    ["Версия данных", r => r.dataset?.version.slice(0, 12) ?? "Нет сведений"],
    ["Размер входа", r => imageSize(r) + " × " + imageSize(r)], ["Метрика", metric],
    ["Версия метрики", r => r.metricVersion ?? "Нет сведений"],
    ["Версия схемы", r => String(r.config.schema_version ?? "Старая запись")],
    ["Seed обучения", r => String(r.training?.seed ?? "—")],
    ["Оптимизатор", r => r.training ? `${r.training.optimizer} · ${r.training.lr}` : "—"],
    ["Размер пакета", r => String(r.training?.batchSize ?? "—")],
    ["Каналы", r => r.config.widths.join(" → ")], ["Активация", r => r.config.activation],
    ["Эпохи", r => String(r.config.epochs)], ["Лучшая эпоха", r => String(r.best ?? "—")],
  ];
  if (compatible) {
    rows.push([metric(run) + " · тест", r => r.testAccuracy == null ? "—" : percent(r.testAccuracy)]);
    if (run.secondary != null) rows.push([secondaryName(run), r => r.secondary == null ? "—" : percent(r.secondary)]);
    rows.push(["Loss · тест", r => r.testLoss?.toFixed(4) ?? "—"]);
  }
  return <section className="vl-report">
    <label>Сравнить с экспериментом
      <select value={other?.id ?? ""} onChange={e => setId(e.target.value)}>
        <option value="">Выберите запуск</option>
        {others.map(r => <option key={r.id} value={r.id}>{date(r.started)} · {sourceName(r)} · {r.config.epochs} эпох · {r.config.activation}</option>)}
      </select>
    </label>
    {other && <>
      {compatible && run.testAccuracy != null && other.testAccuracy != null
        ? <p>Разница по метрике {metric(run)} (текущий минус выбранный) — {((run.testAccuracy - other.testAccuracy) * 100).toFixed(2)} п. п.</p>
        : <p>Не подтверждено совпадение данных, разбиения или метода расчёта. Сравнение метрик отключено.</p>}
      <table><thead><tr><th>Параметр</th><th>Текущий</th><th>Выбранный</th></tr></thead>
        <tbody>{rows.map(([name, value]) => <tr key={name} className={value(run) === value(other) ? "" : "vl-diff"}>
          <th scope="row">{name}</th><td>{value(run)}</td><td>{value(other)}</td>
        </tr>)}</tbody>
      </table>
    </>}
  </section>;
}

function Chart({ values, metric, label }: { values: number[]; metric?: string; label?: string }) {
  const accuracy = Boolean(metric);
  const max = accuracy ? 1 : Math.max(0.001, ...values);
  const title = label ?? metric ?? "Loss";
  const format = (n: number) => accuracy ? percent(n) : n.toFixed(3);
  const points = values.map((n, i) => [8 + (i * 280) / Math.max(1, values.length - 1), 93 - n / max * 84]);
  return (
    <figure>
      <figcaption>{title} · {format(values[values.length - 1])}</figcaption>
      <svg viewBox="0 0 296 102" role="img" aria-label={title + " по эпохам"}>
        <path d="M8 9H288 M8 51H288 M8 93H288" stroke="#d5daeb" />
        <polyline fill="none" stroke={accuracy ? "#098267" : "#5045df"} strokeWidth="2.5"
          points={points.map((p) => p.join(",")).join(" ")} />
        {points.map(([x, y], i) => (
          <circle key={x} cx={x} cy={y} r="3" fill={accuracy ? "#098267" : "#5045df"}>
            <title>Эпоха {i + 1} · {format(values[i])}</title>
          </circle>
        ))}
      </svg>
      <small>Эпохи 1–{values.length} · шкала от 0 до {format(max)}</small>
    </figure>
  );
}

function RestoreConfig({ config, course, restore }: {
  config: Draft; course?: Course; restore: (value: Draft) => void;
}) {
  const { task, widths, activation, epochs, size } = config;
  const allowed = validDraft(config) && (!course || (task === course.kind && epochs <= course.epochs &&
    widths.length <= course.blocks && Math.max(...widths) <= course.channels && (size ?? 48) <= (course.template.size ?? 48)));
  if (!allowed) return <p>Параметры несовместимы с текущей схемой или ограничениями проекта.</p>;
  return <button type="button" onClick={() => restore({ task, widths, activation, epochs, size, schema_version: 1 })}>
    Восстановить параметры в черновик
  </button>;
}

export function Experiments({ project, draft, results, course, learner, save, restore }: {
  restore?: (value: Draft) => void;
  project: number; draft: Draft; results: boolean; course?: Course; learner?: number; save?: Save;
}) {
  const url = "/visionlab/projects/" + project + "/experiments/";
  const [source, setSource] = useState(course ? "project" : "demo");
  const [selected, setSelected] = useState("");
  const [sending, setSending] = useState(false);
  const pending = useRef<{ body: string; key: string; latest?: string } | null>(null);
  const [error, setError] = useState("");
  const query = useQuery({
    queryKey: ["visionlab-runs", project, learner, window.APP_SETTINGS?.user?.id],
    queryFn: () => request(url + (learner ? "?learner=" + learner : "")),
    refetchInterval: (data) => active(data?.[0]) ? 2000 : 15000,
    retry: 1,
  });
  const quality = useQuality(results ? undefined : course, draft.size ?? 48);
  const runs = query.data ?? [];
  const latest = runs[0];
  const run = (results && runs.find((r) => r.id === selected)) || latest;

  async function send(data: object) {
    setSending(true);
    setError("");
    try {
      const body = url + JSON.stringify(data);
      if (!("cancel" in data) && (pending.current?.body !== body || pending.current?.latest !== latest?.id)) {
        pending.current = { body, latest: latest?.id, key: Array.from(crypto.getRandomValues(new Uint32Array(4))).join("-") };
      }
      await request(url, data, pending.current?.body === body ? pending.current.key : undefined);
      pending.current = null;
      setSelected("");
    } catch (e) {
      setError(e instanceof Error ? e.message : "Ошибка запроса.");
    } finally {
      await query.refetch();
      setSending(false);
    }
  }

  return (
    <div className="vl-runs">
      {!results && <>
        <label>Данные для обучения
          <select disabled={!!course} value={source} onChange={(e) => { setSource(e.target.value); setError(""); }}>
            <option value="demo">Демонабор · 120 изображений</option>
            <option value="project">Готовые задания проекта</option>
          </select>
        </label>
        <p>{source === "demo" ? "Круги и квадраты генерируются отдельно. Разметка проекта не меняется." :
          requirements[draft.task] + " Минимум 5 изображений каждого класса. До 500 файлов суммарно до 64 МБ."}</p>
        {course && <div>
          {quality.isFetching ? <p role="status">Проверяем файлы, разметку и разбиение…</p> :
            quality.isError ? <p role="alert">Не удалось проверить набор.</p> :
            quality.data && <QualityReport report={quality.data} />}
          <button type="button" disabled={quality.isFetching} onClick={() => quality.refetch()}>Проверить ещё раз</button>
        </div>}
        {course && (!course.tasks.length || course.done !== course.tasks.length) &&
          <p>Перед запуском разметьте все изображения проекта.</p>}
        {active(latest) ? (
          <button type="button" disabled={sending || latest.state === "stopping"} onClick={() => send({ cancel: latest.id })}>
            {latest.state === "stopping" ? "Остановка…" : "Остановить обучение"}
          </button>
        ) : (
          <button type="button" className="vl-primary"
            disabled={sending || !query.data || !validDraft(draft) || (!!course && (quality.isFetching || quality.isError || !quality.data || !!quality.data.errors.length || draft.epochs > course.epochs || !course.tasks.length || course.done !== course.tasks.length))}
            onClick={() => send({ ...draft, source, schema_version: 1 })}>{sending ? "Подготовка…" : "Начать обучение"}</button>
        )}
        {error && <p role="alert">{error}</p>}
      </>}
      {query.isError && <p role="alert">Сервис экспериментов недоступен. Проверьте подключение к стенду.</p>}
      {query.isLoading && <p>Загрузка экспериментов…</p>}
      {results && !run && query.isSuccess && <p>Пока нет запусков. Перейдите на вкладку «Обучение».</p>}
      {results && run && <label>Эксперимент
        <select value={run.id} onChange={(e) => setSelected(e.target.value)}>
          {runs.map((r) => <option key={r.id} value={r.id}>
            {new Date(r.started * 1000).toLocaleString("ru-RU")} · {tasks[r.config.task].title} · {sourceName(r)} · {states[r.state]}
          </option>)}
        </select>
      </label>}
      {run && <article>
        <h3 aria-live="polite">{states[run.state]} · {run.metrics.length} из {run.config.epochs} эпох
          {run.config.epochs > 0 && ` · ${Math.floor(100 * run.metrics.length / run.config.epochs)}%`}</h3>
        <p>Код запуска · <code>{run.id}</code>
          {run.maxAttempts && <> · Попытки — {run.attempt ?? 0} из {run.maxAttempts}</>}</p>
        {run.state === "preparing" && <p role="status">Готовим изображения и модель к первой эпохе.</p>}
        {run.state === "stopping" && <p role="status">Остановка запрошена. Ждём завершения текущей операции.</p>}
        {run.offline && run.state === "stopping" && <p role="alert">Сервис обучения не отвечает. Запрос на остановку сохранён.</p>}
        {run.offline && run.state !== "stopping" && <p role="alert">Сервис обучения не отвечает более 30 секунд. Задание сохранено. После восстановления сервиса повтор возможен в пределах лимита попыток.</p>}
        {run.events?.some(e => e.reason === "progress_timeout") && <p role="status">
          {run.state === "done" ? "Обучение завершено после автоматического повтора."
            : "Обучение прерывалось из-за отсутствия прогресса. Подробности в истории."}
        </p>}
        <TrainingHistory run={run} />
        <p>{tasks[run.config.task].title} · {sourceName(run)} · {run.config.widths.join(" → ")} · {run.config.activation} · {imageSize(run)} × {imageSize(run)}</p>
        {run.error && <p role="alert">{run.error}</p>}
        {run.sizes && <p>Обучение — {run.sizes.train}, валидация — {run.sizes.validation}, тест — {run.sizes.test}.
          {" "}Классы — {run.classes?.join(", ")}.</p>}
        {run.state === "running" && <progress aria-label="Обучение" value={run.metrics.length} max={run.config.epochs} />}
        {results && <Dataset run={run} />}
        {run.metrics.length > 0 && <>
          <strong>Метрики по эпохам</strong>
          <div className="vl-charts">
            {run.metrics.every(m => m.trainLoss != null) &&
              <Chart values={run.metrics.map(m => m.trainLoss!)} label="Loss · обучение" />}
            <Chart values={run.metrics.map((m) => m.loss)} label="Loss · валидация" />
            <Chart values={run.metrics.map((m) => m.accuracy)} metric={metric(run)} />
            {run.metrics.every(m => m.secondary != null) &&
              <Chart values={run.metrics.map(m => m.secondary ?? 0)} metric={secondaryName(run)} />}
          </div>
          <details className="vl-report"><summary>Значения по эпохам</summary>
            <table><thead><tr><th>Эпоха</th><th>Loss обучения</th><th>Loss валидации</th>
              <th>{metric(run)} · валидация</th>{run.metrics.some(m => m.secondary != null) && <th>{secondaryName(run)}</th>}</tr></thead>
              <tbody>{run.metrics.map(m => <tr key={m.epoch}><th scope="row">{m.epoch}</th>
                <td>{m.trainLoss?.toFixed(4) ?? "—"}</td><td>{m.loss.toFixed(4)}</td><td>{percent(m.accuracy)}</td>
                {run.metrics.some(row => row.secondary != null) && <td>{m.secondary == null ? "—" : percent(m.secondary)}</td>}
              </tr>)}</tbody>
            </table>
          </details>
        </>}
        {run.state === "done" && run.testAccuracy != null && <>
          <p>Лучшая эпоха — {run.best}. На тесте {metric(run)} {percent(run.testAccuracy)}, Loss {run.testLoss?.toFixed(3)}.</p>
          {run.secondary != null && <p>{secondaryName(run)} на тесте · <b>{percent(run.secondary)}</b>. {run.config.task === 1
            ? "Recall показывает долю найденных объектов при уверенности от 40% и IoU от 0,5. mAP оценивает качество поиска по классам."
            : "IoU и Dice показывают совпадение масок модели с эталоном. Фон исключён из среднего."}</p>}
          {results && run.examples && <TestExamples key={run.id} url={url + "?examples=" + run.id + (learner ? "&learner=" + learner : "")} />}
          {results && restore && <RestoreConfig config={run.config} course={course} restore={restore} />}
          {results && <Compare key={run.id} run={run} runs={runs} />}
          {results && run.artifact && <details className="vl-report">
            <summary>Параметры обучения и файл модели</summary>
            <p>Версия схемы — {run.config.schema_version ?? "не указана"} · Версия метрики — {run.metricVersion ?? "не указана"}</p>
            {run.dimensions && <p>Вход — {run.dimensions.input.join(" × ")} · Выход — {run.dimensions.output.join(" × ")}</p>}
            {run.environment && <p>Python {run.environment.python} · NumPy {run.environment.numpy} · Pillow {run.environment.pillow}
              {" "}· CPU · Потоков — {run.environment.threads}</p>}
            {run.dimensions && <p>Лучшая эпоха определяется по максимуму метрики на валидации. При равенстве выбирается меньшая ошибка.
              Тестовая выборка используется после выбора весов.</p>}
            {run.training && <p>PyTorch {run.torchVersion} · {run.training.optimizer} · Шаг обучения {run.training.lr}
              {" "}· Размер пакета {run.training.batchSize} · Seed {run.training.seed}</p>}
            <p>Размер файла — {run.artifact.size.toLocaleString("ru-RU")} байт</p>
            <p>SHA-256 весов<br /><code style={{ overflowWrap: "anywhere" }}>{run.artifact.sha256}</code></p>
            {run.trainerSha256 && <p>SHA-256 кода обучения<br />
              <code style={{ overflowWrap: "anywhere" }}>{run.trainerSha256}</code></p>}
          </details>}
          <a className="vl-button" href={url + "?download=" + run.id + (learner ? "&learner=" + learner : "")} download>Скачать веса модели (.pt)</a>
          {results && !learner && <Prediction key={run.id} task={run.config.task} url={url + "?predict=" + run.id} />}
        </>}
        {learner && save && !active(run) && <button type="button" onClick={async () => {
          if (!window.confirm("Убрать эксперимент в архив? Разметка ученика сохранится.")) return;
          if (await save({ action: "reset", project, user: learner, run: run.id })) {
            setSelected("");
            await query.refetch();
          }
        }}>Сбросить результат</button>}
      </article>}
    </div>
  );
}
