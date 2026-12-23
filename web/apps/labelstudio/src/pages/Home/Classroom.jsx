import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link, useLocation, useHistory } from "react-router-dom";
import { schoolApi } from "./schoolApi";
import { DatasetPanel } from "./DatasetPanel";
import { Workspace } from "./Workspace";
import { Experiments } from "./Experiments";
import { StudentEditor } from "./StudentEditor";
import { tasks, activations } from "./draft";
import "./VisionLab.css";
import "./Classroom.css";

const roles = { admin: "Администратор", teacher: "Преподаватель", student: "Ученик" };
const actions = { role: "Смена роли", group: "Группа", create: "Создание проекта", configure: "Настройки",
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
  const spec = tasks[kind];
  return <section><h2>{course ? "Назначения и ограничения" : "Новый учебный проект"}</h2>
    <form onSubmit={async e => {
      e.preventDefault();
      const f = new FormData(e.currentTarget);
      const n = name => Number(f.get(name));
      if (await save({ action: course ? "configure" : "create", project: course?.id, title: f.get("title"),
        description: f.get("description"), kind, labels: String(f.get("labels")).split(",").map(s => s.trim()),
        groups: f.getAll("groups").map(Number), students: f.getAll("students").map(Number),
        smallSample: n("smallSample"), imbalance: n("imbalance"),
        epochs: n("epochs"), channels: n("channels"), blocks: n("blocks"),
        template: { ...(kind ? { size: n("size") } : {}), widths: String(f.get("widths")).trim().split(/[ ,]+/).map(Number),
          activation: f.get("activation"), epochs: n("initial") },
      })) close();
    }}>
      {!course && <>
        <label>Название<input name="title" required minLength={3} maxLength={100} placeholder="Геометрические фигуры" /></label>
        <label>Задание<input name="description" maxLength={1500} placeholder="Что нужно сделать?" /></label>
        <label>Тип задачи<select value={kind} onChange={e => setKind(Number(e.target.value))}>
          {tasks.map((t, i) => <option key={t.title} value={i}>{t.title}</option>)}</select></label>
        <label>Классы через запятую<input required name="labels" defaultValue="Круг, Квадрат" /></label>
      </>}
      <div className="school-columns">
        <Checklist name="groups" title="Группы" list={data.groups} selected={course?.groups} />
        <Checklist name="students" title="Индивидуально" list={data.people.filter(p => p.role === "student")} selected={course?.students} />
      </div>
      <h3>Ограничения для учеников</h3>
      <div className="vl-line" key={kind}>
        <label>Эпохи до<input name="epochs" type="number" min={1} max={50} required defaultValue={course?.epochs ?? 20} /></label>
        <label>Блоки до<input name="blocks" type="number" min={spec.min} max={spec.max} required defaultValue={course?.blocks ?? 4} /></label>
        {kind !== 0 && <label>Размер по умолчанию и максимум<select name="size" defaultValue={course?.template.size ?? 48}>
          {[48, 64, 96].map(n => <option key={n} value={n}>{n} × {n}</option>)}
        </select></label>}
        <label>Каналы до<select name="channels" defaultValue={course?.channels ?? 64}>
          {spec.widths.map(n => <option key={n}>{n}</option>)}</select></label>
      </div>
      <h3>Предупреждения о данных</h3>
      <div className="vl-line">
        <label>Изображений меньше<input type="number" required name="smallSample" min={5} max={500} defaultValue={course?.smallSample ?? 30} /></label>
        <label>Соотношение классов больше, чем N к 1<input type="number" required name="imbalance" min={2} max={20} defaultValue={course?.imbalance ?? 3} /></label>
      </div>
      <h3>Стартовый шаблон</h3>
      <div className="vl-line">
        <label>Каналы по слоям<input name="widths" required defaultValue={course?.template.widths.join(", ") ?? "16, 32"} /></label>
        <label>Активация<select name="activation" defaultValue={course?.template.activation ?? "ReLU"}>
          {activations.map(a => <option key={a}>{a}</option>)}</select></label>
        <label>Эпохи<input name="initial" type="number" min={1} max={50} required defaultValue={course?.template.epochs ?? 10} /></label>
      </div>
      <div className="vl-line"><button type="button" onClick={close}>Отмена</button>
        <button className="vl-primary">{course ? "Сохранить" : "Создать проект"}</button></div>
    </form>
  </section>;
}

function Manage({ course, save, edit, refresh }) {
  const [student, setStudent] = useState(0);
  const current = course.progress.find(p => p.id === student);
  return <section>
    <h2>{course.title}</h2>
    <p>{tasks[course.kind].title} · {course.labels.join(", ")} · Изображений — {course.tasks.length}</p>
    <p>{course.description}</p>
    <div className="vl-line">
      <button onClick={edit}>Назначения и ограничения</button>
      <button onClick={() => {
        if (window.confirm(course.archived ? "Вернуть доступ к проекту?" : "Скрыть проект от учеников? Ответы сохранятся."))
          save({ action: "archive", project: course.id, archived: !course.archived });
      }}>{course.archived ? "Восстановить" : "В архив"}</button>
    </div>
    {!course.archived && <DatasetPanel course={course} save={save} refresh={refresh} />}
    <h3>Прогресс учеников</h3>
    {!course.progress.length && <p>Назначьте группу или отдельных учеников в настройках проекта.</p>}
    {course.progress.map(p => <div key={p.id} className="school-row vl-line">
      <b>{p.email}</b><span>Готово {p.done} из {course.tasks.length}</span>
      <span>Запусков — {p.runs} · {states[p.last] ?? "Нет результатов"}</span>
      <button aria-expanded={student === p.id} aria-label={(student === p.id ? "Скрыть " : "Посмотреть ") + p.email} onClick={() => setStudent(student === p.id ? 0 : p.id)}>{student === p.id ? "Скрыть" : "Посмотреть"}</button>
    </div>)}
    {current && <div key={student}><h3>{current.email}</h3>
      <Experiments results project={course.id} learner={student} save={save} draft={course.template} />
      <StudentEditor course={course} save={save} learner={student} />
    </div>}
  </section>;
}

function Administration({ data, save }) {
  const q = data.queue;
  return <section>
    <h2>Пользователи и роли</h2>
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
    {panel === "admin" && view === "admin" ? <Administration data={data} save={save} /> :
      panel === "groups" && !student ? <Groups data={data} save={save} /> :
      panel === "new" && !student ? <Settings data={data} save={save} close={() => history.push(base)} /> :
      panel === "edit" && !student && course ? <Settings data={data} course={course} save={save} close={() => history.push(url)} /> :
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
          <Manage refresh={() => query.refetch()} key={course.id} course={course} save={save} edit={() => history.push(url + "&panel=edit")} />}
      </div>}
  </main>;
}
