import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link, useLocation, useHistory } from "react-router-dom";
import { schoolApi } from "./schoolApi";
import { DatasetPanel } from "./DatasetPanel";
import { ProjectMetadata, Workspace } from "./Workspace";
import { Experiments } from "./Experiments";
import { StudentEditor } from "./StudentEditor";
import { tasks, activations } from "./draft";
import "./VisionLab.css";
import "./Classroom.css";

const roles = { admin: "Администратор", teacher: "Преподаватель", student: "Ученик" };
const actions = { delete_project: "Удаление проекта", edit_project: "Редактирование проекта", role: "Смена роли", group: "Группа", create: "Создание проекта", configure: "Настройки",
  exclude: "Изменение набора", reset: "Сброс результата", upload: "Загрузка данных", archive: "Изменение статуса" };
const states = { queued: "В очереди", preparing: "Подготовка", running: "Обучение", stopping: "Остановка", done: "Завершено", cancelled: "Остановлено", failed: "Ошибка" };

function Checklist({ name, title, list, selected = [] }) {
  return <fieldset><legend>{title}</legend>
    {!list.length && <small>Пока нет доступных записей</small>}
    {list.map(p => <label key={p.id}><input type="checkbox" name={name} value={p.id}
      defaultChecked={selected.includes(p.id)} /> {p.email || p.title}</label>)}
  </fieldset>;
}

function Groups({ data, save }) {
  const [id, setId] = useState(0);
  const group = data.groups.find(g => g.id === id);
  return <section>
    <h2>Учебные группы</h2>
    <p>Ученик появится в списке после регистрации в VisionLab.</p>
    <label>Выбрать группу<select value={id} onChange={e => setId(Number(e.target.value))}>
      <option value={0}>+ Новая группа</option>
      {data.groups.map(g => <option key={g.id} value={g.id}>{g.title} · {g.students.length}</option>)}
    </select></label>
    <form key={id} onSubmit={async e => {
      e.preventDefault();
      const f = new FormData(e.currentTarget);
      if (await save({ action: "group", title: f.get("title"), group: id, students: f.getAll("students").map(Number) })) {
        setId(0);
        if (!id) e.target.reset();
      }
    }}>
      <label>Название группы<input required name="title" maxLength={100} defaultValue={group?.title} placeholder="Группа 1" /></label>
      <Checklist name="students" title="Ученики" list={data.people.filter(p => p.role === "student")} selected={group?.students} />
      <button className="vl-primary">{group ? "Сохранить группу" : "Создать группу"}</button>
    </form>
  </section>;
}

function Settings({ data, course, save, close }) {
  const [kind, setKind] = useState(course?.kind ?? 0);
  const [version] = useState(course?.updatedAt);
  const [preset, setPreset] = useState(null);
  const defaults = course ?? preset;
  const source = preset?.id ?? "";
  const spec = tasks[kind];
  const templates = [
    { id: "shapes", title: "Классификация · Фигуры", kind: 0, labels: ["Круг", "Квадрат", "Треугольник"],
      description: "Выберите фигуру на каждом изображении." },
    { id: "animals", title: "Классификация · Животные", kind: 0, labels: ["Кошка", "Собака", "Птица"],
      description: "Выберите класс животного на фотографии. Для каждого снимка нужен один ответ." },
    { id: "animal-boxes", title: "Детекция · Животные", kind: 1, labels: ["Кошка", "Собака", "Птица", "Другое"],
      description: "Обведите каждое животное отдельной рамкой. Для остальных видов выберите «Другое»." },
    { id: "traffic", title: "Детекция · Транспорт", kind: 1, labels: ["Автомобиль", "Автобус"],
      description: "Обведите каждый автомобиль и автобус прямоугольником." },
    { id: "leaves", title: "Сегментация · Листья", kind: 2, labels: ["Лист"],
      description: "Обведите контур каждого листа многоугольником." },
  ];
  const available = data.projects.filter(p => !p.archived);
  function applyTemplate(id) {
    const next = [...templates, ...available].find(p => String(p.id) === id);
    setPreset(next ?? null);
    setKind(next?.kind ?? 0);
  }
  return <section><h2>{course ? "Назначения и ограничения" : "Новый учебный проект"}</h2>
    <form onSubmit={async e => {
      e.preventDefault();
      const f = new FormData(e.currentTarget);
      const n = name => Number(f.get(name));
      if (await save({ action: course ? "configure" : "create", project: course?.id, title: f.get("title"),
        description: f.get("description"), updatedAt: version, kind,
        labels: course?.schemaLocked ? course.labels : String(f.get("labels")).split(",").map(s => s.trim()),
        groups: f.getAll("groups").map(Number), students: f.getAll("students").map(Number),
        smallSample: n("smallSample"), imbalance: n("imbalance"),
        parallelLimit: f.get("parallelLimit") === "" ? null : n("parallelLimit"),
        epochs: n("epochs"), channels: n("channels"), blocks: n("blocks"),
        template: { ...(kind ? { size: n("size") } : {}), widths: String(f.get("widths")).trim().split(/[ ,]+/).map(Number),
          activation: f.get("activation"), epochs: n("initial") },
      })) close();
    }}>
      {!course && <>
        <label>Название<input name="title" required minLength={3} maxLength={100} placeholder="Геометрические фигуры" /></label>
        <label>Шаблон проекта
          <select value={source} onChange={e => applyTemplate(e.target.value)} aria-describedby="template-help">
            <option value="">Без шаблона</option>
            <optgroup label="Готовые задания">
              {templates.map(t => <option key={t.id} value={t.id}>{t.title}</option>)}
            </optgroup>
            {available.length > 0 && <optgroup label="Из доступных проектов">
              {available.map(p => <option key={p.id} value={p.id}>{p.title} · № {p.id}</option>)}
            </optgroup>}
          </select>
        </label>
        <small id="template-help">Выбор заменит задание, тип задачи, классы и настройки обучения. Изображения, назначения и результаты не копируются.</small>
        <label>Задание<textarea key={source} name="description" rows={3} maxLength={1500}
          defaultValue={preset?.description ?? ""} placeholder="Что нужно сделать?" /></label>
      </>}
      {course && <h3>Разметка</h3>}
      {course?.schemaLocked && <p>Тип задачи и классы зафиксированы из-за разметки или экспериментов. Для изменений создайте проект из шаблона.</p>}
      <fieldset disabled={course?.schemaLocked}>
        <legend>Схема разметки</legend>
        <label>Тип задачи<select value={kind} onChange={e => setKind(Number(e.target.value))}>
          {tasks.map((t, i) => <option key={t.title} value={i}>{t.title}</option>)}</select></label>
        <label>Классы через запятую<input required name="labels" key={source} defaultValue={defaults?.labels.join(", ") ?? "Круг, Квадрат"} /></label>
      </fieldset>
      <div className="school-columns">
        <Checklist name="groups" title="Группы" list={data.groups} selected={course?.groups} />
        <Checklist name="students" title="Индивидуально" list={data.people.filter(p => p.role === "student")} selected={course?.students} />
      </div>
      <h3>Ограничения для учеников</h3>
      <div className="vl-line" key={source + ":" + kind}>
        <label>Одновременных заданий в проекте
          <input name="parallelLimit" type="number" min={1} max={32} placeholder="По настройкам стенда"
            aria-describedby="parallel-help" defaultValue={defaults?.parallelLimit ?? ""} />
        </label>
        <label>Эпохи до<input name="epochs" type="number" min={1} max={50} required defaultValue={defaults?.epochs ?? 20} /></label>
        <label>Блоки до<input name="blocks" type="number" min={spec.min} max={spec.max} required defaultValue={defaults?.blocks ?? 4} /></label>
        {kind !== 0 && <label>Размер по умолчанию и максимум<select name="size" defaultValue={defaults?.template?.size ?? 48}>
          {[48, 64, 96].map(n => <option key={n} value={n}>{n} × {n}</option>)}
        </select></label>}
        <label>Каналы до<select name="channels" defaultValue={defaults?.channels ?? 64}>
          {spec.widths.map(n => <option key={n}>{n}</option>)}</select></label>
      </div>
      <small id="parallel-help">От 1 до 32. Пустое поле оставляет лимит стенда. Сейчас стенд разрешает до {data.parallelCeiling} одновременно.
        Лишние задания ждут в очереди. Меняйте лимит после завершения всех заданий проекта.</small>
      <h3>Предупреждения о данных</h3>
      <div className="vl-line" key={"warnings-" + source}>
        <label>Изображений меньше<input type="number" required name="smallSample" min={5} max={500} defaultValue={defaults?.smallSample ?? 30} /></label>
        <label>Соотношение классов больше, чем N к 1<input type="number" required name="imbalance" min={2} max={20} defaultValue={defaults?.imbalance ?? 3} /></label>
      </div>
      <h3>Стартовый шаблон</h3>
      <div className="vl-line" key={"model-" + source}>
        <label>Каналы по слоям<input name="widths" required defaultValue={defaults?.template?.widths.join(", ") ?? "16, 32"} /></label>
        <label>Активация<select name="activation" defaultValue={defaults?.template?.activation ?? "ReLU"}>
          {activations.map(a => <option key={a}>{a}</option>)}</select></label>
        <label>Эпохи<input name="initial" type="number" min={1} max={50} required defaultValue={defaults?.template?.epochs ?? 10} /></label>
      </div>
      <div className="vl-line"><button type="button" onClick={close}>Отмена</button>
        <button className="vl-primary">{course ? "Сохранить" : "Создать проект"}</button></div>
    </form>
  </section>;
}

function ProjectEditor({ course, save, close }) {
  // Keep the version seen when the form opened, even when the dashboard refreshes.
  const [original] = useState(course);
  const [title, setTitle] = useState(course.title ?? "");
  const [description, setDescription] = useState(course.description ?? "");
  const [saving, setSaving] = useState(false);
  const length = Array.from(title.trim()).length;
  const invalid = length < 3 || length > 100;
  const outdated = original.updatedAt !== course.updatedAt;
  const changed = title.trim() !== original.title || description.trim() !== (original.description ?? "");
  return <form className="school-project-edit" aria-label="Редактирование проекта" onSubmit={async e => {
    e.preventDefault();
    if (invalid || outdated || saving || !changed) return;
    setSaving(true);
    const ok = await save({ action: "edit_project", project: original.id, updatedAt: original.updatedAt,
      title: title.trim(), description });
    setSaving(false);
    if (ok) close(true);
  }}>
    <h3>Редактирование проекта</h3>
    <label>Название проекта
      <input required autoFocus maxLength={100} value={title} disabled={saving} aria-invalid={invalid}
        aria-describedby="project-title-help" onChange={e => setTitle(e.target.value)} />
    </label>
    <small id="project-title-help" aria-live="polite">
      {invalid ? "Введите от 3 до 100 символов без пробелов по краям." : "От 3 до 100 символов"}
    </small>
    <label>Описание проекта
      <textarea rows={4} maxLength={1500} value={description} disabled={saving}
        aria-describedby="project-description-help" onChange={e => setDescription(e.target.value)} />
    </label>
    <small id="project-description-help">{description.length} из 1500 символов</small>
    {outdated && <p role="alert">Проект уже изменён. Скопируйте свой текст, закройте форму и откройте её снова.</p>}
    <div className="vl-line">
      <button type="button" disabled={saving} onClick={() => close(false)}>Отмена</button>
      <button type="submit" className="vl-primary" disabled={saving || invalid || !changed || outdated}>
        {saving ? "Сохранение…" : "Сохранить изменения"}
      </button>
    </div>
  </form>;
}

function ProjectStats({ course }) {
  const stats = course.statistics;
  if (!stats) return null;
  const { images, students, classes, active, completed, total } = stats;
  const ratio = total ? completed / total : 0;
  const percent = ratio > 0 && ratio < 0.001 ? "< 0,1 %" : ratio > 0.999 && ratio < 1 ? "> 99,9 %"
    : ratio.toLocaleString("ru-RU", { style: "percent", maximumFractionDigits: 1 });
  return <div className="school-stats" role="group" aria-label="Статистика проекта">
    <dl>
      <div><dt>Изображений</dt><dd>{images}</dd></div>
      <div><dt>Учеников</dt><dd>{students}</dd></div>
      <div><dt>Классов</dt><dd>{classes}</dd></div>
      <div><dt>Активных запусков</dt><dd>{active}</dd></div>
    </dl>
    {total ? <>
      <div className="vl-line"><b>Разметка · {percent}</b><span>Выполнено заданий — {completed} из {total}</span></div>
      <progress aria-label="Выполнено заданий по разметке" value={completed} max={total} />
    </> : <p>{!images ? "Нет изображений для разметки." : "Задания пока не назначены."}</p>}
  </div>;
}

function DeleteProject({ course, save, onDeleted }) {
  const [confirmation, setConfirmation] = useState("");
  if (course.deletionBlock) return <p>Удаление недоступно. {course.deletionBlock}</p>;
  return <details className="school-delete">
    <summary>Удалить проект</summary>
    <form onSubmit={async e => {
      e.preventDefault();
      if (confirmation === course.title && await save({ action: "delete_project", project: course.id,
        confirmation, updatedAt: course.updatedAt })) onDeleted();
    }}>
      <p>Проект № {course.id} будет удалён без возможности восстановления из архива.</p>
      <label>Для подтверждения введите «{course.title}»
        <input required autoComplete="off" value={confirmation} onChange={e => setConfirmation(e.target.value)} />
      </label>
      <button disabled={confirmation !== course.title}>Удалить навсегда</button>
    </form>
  </details>;
}

function Manage({ course, save, edit, refresh, admin, onDeleted }) {
  const [editing, setEditing] = useState(false);
  const [saved, setSaved] = useState(false);
  const [student, setStudent] = useState(0);
  const current = course.progress.find(p => p.id === student);
  return <section>
    <h2>{course.title}</h2>
    <ProjectMetadata course={course} />
    <p>{tasks[course.kind].title} · {course.labels.join(", ")}</p>
    {editing && !course.archived ? <ProjectEditor course={course} save={save}
      close={ok => { setEditing(false); setSaved(ok); }} /> : <>
      {course.description && <p className="school-description">{course.description}</p>}
      <div className="vl-line">
        {!course.archived && <button onClick={() => { setEditing(true); setSaved(false); }}>Редактировать проект</button>}
        {!course.archived && <button onClick={edit}>Назначения и ограничения</button>}
        <button disabled={!course.archived && course.statistics.active > 0} onClick={() => {
          if (window.confirm(course.archived ? "Вернуть доступ к проекту?" : "Скрыть проект от учеников? Ответы сохранятся."))
            save({ action: "archive", project: course.id, archived: !course.archived });
        }}>{course.archived ? "Восстановить" : "В архив"}</button>
      </div>
      {course.archived ? <>
        <p role="status">Проект в архиве. Доступ учеников приостановлен. Разметка и эксперименты сохранены.</p>
        {admin && <DeleteProject course={course} save={save} onDeleted={onDeleted} />}
      </> : course.statistics.active > 0 && <p>Чтобы отправить проект в архив, завершите обучение.</p>}
      {saved && !course.archived && <p role="status">Изменения проекта сохранены.</p>}
    </>}
    <ProjectStats course={course} />
    {!course.archived && <DatasetPanel course={course} save={save} refresh={refresh} />}
    <h3>Прогресс учеников</h3>
    {!course.archived && !course.progress.length && <p>Назначьте группу или отдельных учеников в настройках проекта.</p>}
    {course.progress.map(p => <div key={p.id} className="school-row vl-line">
      <b>{p.email}</b><span>Готово {p.done} из {course.tasks.length}</span>
      <span>Запусков — {p.runs} · {states[p.last] ?? "Нет результатов"}</span>
      <button aria-expanded={student === p.id} aria-label={(student === p.id ? "Скрыть " : "Посмотреть ") + p.email} onClick={() => setStudent(student === p.id ? 0 : p.id)}>{student === p.id ? "Скрыть" : "Посмотреть"}</button>
    </div>)}
    {current && <div key={student}><h3>{current.email}</h3>
      <Experiments results project={course.id} learner={student} save={course.archived ? undefined : save} draft={course.template} />
      <StudentEditor course={course} save={save} learner={student} />
    </div>}
  </section>;
}

function ResourceMonitor({ data, refresh, refreshing }) {
  const { api, trainer, disk, http } = data.monitor;
  const format = (n, unit = "") => n == null ? "—" : n.toLocaleString("ru-RU") + unit;
  const memory = n => n == null ? "—" : format(Math.round(n / 2 ** 20), " МиБ");
  const space = n => format(Math.round(n / 2 ** 30 * 10) / 10, " ГиБ");
  const clock = t => new Date(t * 1000).toLocaleTimeString("ru-RU");
  const errors = [...(http?.errors ?? []), ...(data.queue?.failures ?? [])]
    .sort((a, b) => b.timestamp - a.timestamp);
  return <section className="school-stats vl-report school-monitor" aria-label="Мониторинг стенда">
    <div className="vl-line">
      <h3>Мониторинг стенда</h3>
      <button type="button" disabled={refreshing} onClick={refresh}>{refreshing ? "Обновление…" : "Обновить показатели"}</button>
    </div>
    <p>Замер в {clock(api.timestamp)} · Обновление каждые 20 с · Обучение на CPU, GPU не используется.</p>
    <dl>
      {[[ "API", api ], [ "Обучение", trainer ]].map(([label, sample]) =>
        <div key={label}>
          <dt>{label} · CPU, ядер</dt>
          <dd>{format(sample?.cpu)}{sample?.cpuLimit != null && " из " + format(sample.cpuLimit)}</dd>
          <dt>Память</dt>
          <dd>{memory(sample?.memory)}{sample?.memoryLimit != null && " из " + memory(sample.memoryLimit)}
          {sample?.memoryLimit > 0 && sample.memory != null &&
            <progress aria-label={"Память · " + label} max={sample.memoryLimit} value={sample.memory} />}
          {sample?.memoryLimit > 0 && sample.memory >= sample.memoryLimit * 0.9 && <strong>Занято не менее 90% памяти</strong>}
          </dd>
        </div>)}
      <div>
        <dt>Диск экспериментов · свободно</dt>
        <dd>{disk ? space(disk.free) : "—"}</dd>
        {disk?.total > 0 && <>
          <dt>Общий объём</dt><dd>{space(disk.total)}
          <progress aria-label="Занято на диске" max={disk.total} value={disk.total - disk.free} />
          {disk.free < disk.total * 0.1 && <strong>Свободно меньше 10%</strong>}
          </dd>
        </>}
      </div>
    </dl>
    {(!data.online || !trainer) && <p role="status">{data.online ? "Нет свежих данных о ресурсах обучения." : "Сервис обучения недоступен."}</p>}
    <h3>API за последние 5 минут</h3>
    {http ? <>
      <dl>
        <div><dt>Запросы</dt><dd>{format(http.count)}</dd></div>
        <div><dt>Задержка p95</dt><dd>{format(http.p95, " мс")}</dd></div>
        <div><dt>Ответы 4xx</dt><dd>{http.rejected}</dd></div>
        <div><dt>Ошибки 5xx</dt><dd>{http.failed} · {format(http.errorRate, "%")}</dd></div>
      </dl>
      {http.capped && <p>Показаны последние 10 000 запросов.</p>}
    </> : <p role="status">Статистика API временно недоступна.</p>}
    <details>
      <summary>Журнал ошибок организации · {errors.length}</summary>
      <p>До 10 ответов API с кодом 4xx или 5xx за 5 минут и до 10 последних сбоев обучения. Идентификатор запроса связывает событие с журналом Docker.</p>
      {!errors.length ? <p>Ошибок нет.</p> : <table>
        <thead><tr><th>Время</th><th>Событие</th><th>Идентификатор запроса</th></tr></thead>
        <tbody>{errors.map(e => <tr key={e.job ?? e.requestId}>
          <td>{new Date(e.timestamp * 1000).toLocaleString("ru-RU")}</td>
          <td>{e.job ? "Проект № " + e.project + " · сбой задания " + e.job : "HTTP " + e.code + " · " + (e.route || "API")}</td>
          <td><code>{e.requestId}</code></td>
        </tr>)}</tbody>
      </table>}
    </details>
  </section>;
}

function Administration({ data, save, refresh, refreshing }) {
  const q = data.queue;
  return <section>
    <h2>Пользователи и журнал</h2>
    {data.monitor && <ResourceMonitor data={data} refresh={refresh} refreshing={refreshing} />}
    <h3>Пользователи и роли</h3>
    <p>Новые участники становятся учениками. Для проверки с другого аккаунта откройте
      {" "}<code>{window.location.origin}/user/signup/</code> в приватном окне.
      После регистрации обновите список и назначьте преподавателя или добавьте ученика в группу.</p>
    <p>Сервис обучения · {data.online ? "на связи" : "недоступен"}</p>
    {q && <section className="vl-report" aria-label="Очередь обучения">
      <h3>Очередь учебных проектов</h3>
      <p>Ожидают — {q.queued} · Подготовка — {q.preparing} · Обучение — {q.running} · Остановка — {q.stopping} · Ошибок — {q.failed} · Повторных попыток — {q.retries}</p>
      <p>Старейшее задание в очереди · {q.queued ? q.oldest + " с" : "нет заданий"}.
        {" "}Последний сигнал · {q.heartbeat == null ? "нет данных" : q.heartbeat + " с назад"}.</p>
      <p>Одновременно на стенде — {q.limits.global}, в проекте — {q.limits.project}, у ученика — {q.limits.user}.
        {" "}Попыток на запуск — {q.limits.attempts}.</p>
      {q.invalid > 0 && <p role="alert">Повреждено записей — {q.invalid}. Проверьте журнал тренера.</p>}
    </section>}
    {data.people.map(p => <div className="school-row vl-line" key={p.id}>
      <b>{p.email}</b><span>{roles[p.role]}</span>
      {p.role !== "admin" && <button onClick={() => {
        const role = p.role === "teacher" ? "student" : "teacher";
        if (window.confirm("Назначить " + p.email + " роль «" + roles[role] + "»?"))
          save({ action: "role", user: p.id, role });
      }}>{p.role === "teacher" ? "Сделать учеником" : "Назначить преподавателем"}</button>}
    </div>)}
    <h3>Последние действия</h3>
    {!data.events?.length && <p>Изменений пока нет.</p>}
    {data.events?.map((e, i) => <div key={i} className="school-row">
      {new Date(e.created).toLocaleString("ru-RU")} · {e.actor__email} · {actions[e.action]} · {Object.values(e.details).map(v => roles[v] || String(v)).join(" / ")}
    </div>)}
  </section>;
}

export function Classroom() {
  const params = new URLSearchParams(useLocation().search);
  const history = useHistory();
  const id = Number(params.get("project"));
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const query = useQuery({ queryKey: ["school", window.APP_SETTINGS.user.id], queryFn: () => schoolApi(),
    refetchInterval: 20000, retry: 1 });
  const data = query.data;
  if (!data) return <main className="vl">{query.isError ? "Кабинет недоступен. " : "Загрузка… "}
    <a href="/">Обновить</a> · <button form="logout-form" type="submit">Выйти</button></main>;
  const admin = data.role === "admin";
  const view = admin && Object.keys(roles).includes(params.get("view")) ? params.get("view") : data.role;
  const student = view === "student";
  const base = "/?school=1&view=" + view;
  const panel = params.get("panel");
  const projects = data.projects.filter(p => !student || !p.archived);
  const course = projects.find(p => p.id === id) ?? projects[0];
  const url = base + "&project=" + course?.id;
  async function save(body) {
    if (busy) return false;
    setMessage("");
    setBusy(true);
    try {
      await schoolApi("", body);
      await query.refetch();
      return true;
    } catch (e) {
      setMessage(e.message);
      return false;
    } finally { setBusy(false); }
  }
  return <main className="vl school">
    <header className="vl-line">
      <span className="vl-brand">VisionLab</span>
      <span>{data.email} · {roles[data.role]}</span>
      {admin && <>
        <a href="/">Лаборатория</a>
        <select aria-label="Просмотр кабинета" value={view} onChange={e => history.push("/?school=1&view=" + e.target.value)}>
          {Object.entries(roles).map(([v, label]) => <option key={v} value={v}>{label}</option>)}
        </select>
      </>}
      <button form="logout-form" type="submit">Выйти</button>
    </header>
    {admin && view !== "admin" && <p>Предпросмотр кабинета. Вы действуете от своего имени с правами администратора.</p>}
    <nav aria-label="Учебный кабинет">
      <Link to={base} aria-current={!panel ? "page" : undefined}>Учебные проекты</Link>
      {!student && <Link to={base + "&panel=groups"} aria-current={panel === "groups" ? "page" : undefined}>Группы</Link>}
      {view === "admin" && <Link to={base + "&panel=admin"} aria-current={panel === "admin" ? "page" : undefined}>Пользователи и журнал</Link>}
    </nav>
    {message && <div role="alert">{message} <button onClick={() => setMessage("")}>Закрыть</button></div>}
    {busy && <div role="status">Сохранение…</div>}
    {panel === "admin" && view === "admin" ? <Administration data={data} save={save} refresh={() => query.refetch()} refreshing={query.isFetching} /> :
      panel === "groups" && !student ? <Groups data={data} save={save} /> :
      panel === "new" && !student ? <Settings data={data} save={save} close={() => history.push(base)} /> :
      panel === "edit" && !student && course && course.id === id && !course.archived ? <Settings key={course.id} data={data} course={course} save={save} close={() => history.push(url)} /> :
      <div className="vl-grid">
        <aside>
          <h3>Проекты · {projects.length}</h3>
          {!student && <button className="vl-primary" onClick={() => history.push(base + "&panel=new")}>+ Создать проект</button>}
          {projects.map(p => <Link key={p.id} to={base + "&project=" + p.id} aria-current={course?.id === p.id ? "page" : undefined}>
            <b>{p.title}</b><small>{p.archived ? "Архив" : tasks[p.kind].title} · {student ? p.done + " из " + p.tasks.length : "Учеников — " + p.progress.length}</small>
          </Link>)}
        </aside>
        {!course ? <section><h2>{student ? "Пока нет назначенных заданий" : "Первый учебный проект"}</h2>
          <p>{student ? "Когда преподаватель назначит проект, он появится здесь." : "Создайте проект, выберите классы и назначьте учеников."}</p></section> :
          student ? <Workspace key={course.id + JSON.stringify([course.template, course.channels, course.blocks, course.epochs])} course={course} save={save} url={url}
            project={{ id: course.id, title: course.title, task_number: course.tasks.length, finished_task_number: course.done }}
            stage={params.get("stage") ?? "data"} /> :
          <Manage admin={view === "admin"} onDeleted={() => history.replace(base)} refresh={() => query.refetch()} key={course.id + ":" + course.archived} course={course} save={save} edit={() => history.push(url + "&panel=edit")} />}
      </div>}
  </main>;
}
