import { useState } from "react";
import type { Course, Save } from "./schoolApi";
import { StudentEditor } from "./StudentEditor";
import { Experiments } from "./Experiments";
import { Link } from "react-router-dom";
import { activations, initialDraft, readDraft, tasks, validDraft, type Draft } from "./draft";

const stages = [
  ["data", "Разметка"],
  ["model", "Модель"],
  ["train", "Обучение"],
  ["results", "Результаты"],
];

function ProjectTime({ value }: { value: string }) {
  const date = new Date(value);
  return <time dateTime={value} title={date.toLocaleString("ru-RU", { timeZoneName: "short" })}>
    {date.toLocaleString("ru-RU")}
  </time>;
}

export function ProjectMetadata({ course }: { course: Course }) {
  const info = course.metadata;
  if (!info) return null;
  return <dl className="school-metadata" aria-label="Сведения о проекте">
    <div><dt>Владелец</dt><dd>{info.owner || "Не указан"}</dd></div>
    <div><dt>Дата создания</dt><dd><ProjectTime value={info.createdAt} /></dd></div>
    <div><dt>Автор последней правки</dt><dd>{info.editedBy || "Нет данных"}</dd></div>
    <div><dt>Дата изменения</dt><dd>{info.editedAt
      ? <ProjectTime value={info.editedAt} /> : "Нет записей о правках"}</dd></div>
  </dl>;
}

export function Workspace({ project, stage, url, course, save }: {
  project: APIProject; stage: string; url: string; course?: Course; save?: Save;
}) {
  const key = "visionlab:v1:" + window.APP_SETTINGS?.user?.id + ":" + project.id +
    (course ? ":class:" + JSON.stringify([course.template, course.channels, course.blocks, course.epochs]) : "");
  const [draft, setDraft] = useState(() => {
    try {
      if (course && !localStorage.getItem(key)) return course.template;
    } catch { if (course) return course.template; }
    const saved = readDraft(key);
    return course && (saved.task !== course.kind || (saved.size ?? 48) > (course.template.size ?? 48) || saved.epochs > course.epochs ||
      saved.widths.length > course.blocks || Math.max(...saved.widths) > course.channels) ? course.template : saved;
  });
  const [status, setStatus] = useState("");
  const definition = tasks[draft.task];
  const task = course ? { ...definition, max: course.blocks, widths: definition.widths.filter(n => n <= course.channels) } : definition;
  const maxEpochs = course?.epochs ?? 50;
  const total = Number(project.task_number ?? 0);
  const done = Number(project.finished_task_number ?? 0);
  const progress = total ? Math.round((done / total) * 100) : 0;
  const active = stages.some(([id]) => id === stage) ? stage : "data";
  const path = (id: string) => url + "&stage=" + id;

  function update(change: Partial<Draft>) {
    const next = { ...draft, ...change, schema_version: 1 };
    setDraft(next);
    if (!validDraft(next) || next.epochs > maxEpochs) {
      setStatus("Укажите целое число эпох от 1 до " + maxEpochs + ". Изменения пока не сохранены.");
      return;
    }
    try {
      localStorage.setItem(key, JSON.stringify(next));
      setStatus("Черновик сохранён в этом браузере");
    } catch {
      setStatus("Не удалось сохранить черновик. Проверьте настройки браузера.");
    }
  }

  return (
    <section className="vl-work">
      <h2>{project.title}</h2>
      {course && <ProjectMetadata course={course} />}
      <nav aria-label="Этапы проекта">
        {stages.map(([id, title], i) => (
          <Link key={id} to={path(id)} aria-current={active === id ? "step" : undefined}>
            <span>0{i + 1}</span> {title}
          </Link>
        ))}
      </nav>
      {active === "data" && <>
        <div className="vl-line"><h3>Разметка данных</h3><strong>{progress}%</strong></div>
        <progress max={100} value={progress} aria-label="Доля готовых заданий" />
        <dl>
          <div><dt>Всего заданий</dt><dd>{total}</dd></div>
          <div><dt>Готово</dt><dd>{done}</dd></div>
          <div><dt>Осталось</dt><dd>{Math.max(0, total - done)}</dd></div>
        </dl>
        {course && save ? <>
          <p className="school-description">{course.description}</p>
          <StudentEditor course={course} save={save} />
        </> : <>
        <p>{!total ? "Загрузите изображения и настройте классы разметки." :
          done < total ? "Откройте редактор и сохраните разметку для каждого изображения." :
          "Все задания размечены. Проверьте метки перед настройкой модели."}</p>
        <div className="vl-line">
          <Link className="vl-button" data-external to={"/projects/" + project.id + "/data"}>
            {total ? "Открыть редактор" : "Перейти к загрузке"}
          </Link>
        </div>
        </>}
        <Link className="vl-primary" to={path("model")}>К модели →</Link>
      </>}
      {active === "model" && <>
        <h3>Конструктор модели</h3>
        {course && <p><button onClick={() => update(course.template)}>Вернуть шаблон преподавателя</button></p>}
        <div className="vl-line">
          <label>Задача
            <select disabled={!!course} value={draft.task} onChange={(e) => update({ task: Number(e.target.value), size: undefined, widths: initialDraft().widths })}>
              {tasks.map((item, i) => <option key={item.title} value={i}>{item.title}</option>)}
            </select>
          </label>
          {draft.task !== 0 && <label>Размер входного изображения
            <select value={draft.size ?? 48} onChange={e => update({ size: Number(e.target.value) })}>
              {[48, 64, 96].filter(n => !course || n <= (course.template.size ?? 48)).map(n =>
                <option key={n} value={n}>{n} × {n}</option>)}
            </select>
          </label>}
          <label>Активация
            <select value={draft.activation} onChange={(e) => update({ activation: e.target.value })}>
              {activations.map((name) => <option key={name}>{name}</option>)}
            </select>
          </label>
        </div>
        <p>Число каналов · {draft.task === 0 ? "слоёв" : "блоков"} от {task.min} до {task.max}</p>
        <div className="vl-line vl-layers">
          {draft.widths.map((width, index) => (
            <label key={index}>{task.unit} {index + 1}
              <select value={width} onChange={(e) => update({
                widths: draft.widths.map((n, i) => i === index ? Number(e.target.value) : n),
              })}>
                {task.widths.map((n) => <option key={n}>{n}</option>)}
              </select>
            </label>
          ))}
        </div>
        <div className="vl-line">
          <button type="button" disabled={draft.widths.length >= task.max}
            onClick={() => update({ widths: [...draft.widths, Math.min(32, course?.channels ?? 32)] })}>+ Добавить</button>
          <button type="button" disabled={draft.widths.length <= task.min}
            onClick={() => update({ widths: draft.widths.slice(0, -1) })}>Убрать последний</button>
          <Link className="vl-primary" to={path("train")}>К обучению →</Link>
        </div>
      </>}
      {active === "train" && <>
        <h3>Параметры обучения</h3>
        <p>{task.title} · {draft.widths.join(" → ")} · {draft.activation}{draft.task !== 0 && " · " + (draft.size ?? 48) + " × " + (draft.size ?? 48)}</p>
        <label>Число эпох (1–{maxEpochs})
          <input type="number" aria-invalid={!validDraft(draft) || draft.epochs > maxEpochs} aria-describedby="vl-draft-status" min="1" max={maxEpochs} step="1" value={draft.epochs || ""}
            onChange={(e) => update({ epochs: Number(e.target.value) })} />
        </label>
        <Experiments project={project.id} draft={draft} results={false} course={course} />
      </>}
      {active === "results" && <>
        <h3>Результаты экспериментов</h3>
        <Experiments project={project.id} draft={draft} results course={course} restore={update} />
        {status && <p role="status">{status} · <Link to={path("model")}>Открыть модель</Link></p>}
      </>}
      {(active === "model" || active === "train") &&
        <p id="vl-draft-status" role="status">{status || "Изменения сохраняются в этом браузере. "}</p>}
    </section>
  );
}
