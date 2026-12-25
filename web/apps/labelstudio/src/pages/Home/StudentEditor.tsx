import { useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { schoolApi, type Course, type Save } from "./schoolApi";

type Point = [number, number];
type Item = { type: string; value: Record<string, any> };

const bound = (x: number, min = 0, max = 100) => Math.min(max, Math.max(min, x));

export function anchors(v: Item["value"]): Point[] {
  return v.points ?? [[v.x, v.y], [v.x + v.width, v.y], [v.x + v.width, v.y + v.height], [v.x, v.y + v.height]];
}

export function reshape(v: Item["value"], handle: number, dx: number, dy: number) {
  const vertices = anchors(v);
  if (handle < 0) {
    const xs = vertices.map(p => p[0]);
    const ys = vertices.map(p => p[1]);
    dx = bound(dx, -Math.min(...xs), 100 - Math.max(...xs));
    dy = bound(dy, -Math.min(...ys), 100 - Math.max(...ys));
    return v.points ? { ...v, points: vertices.map(([x, y]) => [x + dx, y + dy]) }
      : { ...v, x: v.x + dx, y: v.y + dy };
  }
  const [x, y] = vertices[handle];
  if (v.points) return { ...v, points: vertices.map((p, i) => i === handle ? [bound(x + dx), bound(y + dy)] : p) };
  const [ox, oy] = vertices[(handle + 2) % 4];
  const nx = bound(x + dx);
  const ny = bound(y + dy);
  if (nx === ox || ny === oy) return v;
  return { ...v, x: Math.min(nx, ox), y: Math.min(ny, oy), width: Math.abs(ox - nx), height: Math.abs(oy - ny) };
}

export function StudentEditor({ course, save, learner }: { course: Course; save: Save; learner?: number }) {
  const [selected, select] = useState(-1);
  const drag = useRef<{ id: number; handle: number; x: number; y: number; value: Item["value"] } | null>(null);
  const [taskId, setTaskId] = useState<number>();
  const task = taskId ?? course.tasks[0];
  const index = course.tasks.indexOf(task);
  const [edits, setEdits] = useState<Item[]>();
  const [points, setPoints] = useState<Point[]>([]);
  const [label, setLabel] = useState(course.labels[0]);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const query = useQuery({
    queryKey: ["school-answers", course.id, learner, course.tasks],
    queryFn: () => schoolApi<{ answers: Record<number, Item[]> }>(
      "?project=" + course.id + (learner ? "&learner=" + learner : "")),
  });

  const items = edits ?? query.data?.answers[task] ?? [];
  const tag = ["choices", "rectanglelabels", "polygonlabels"][course.kind];
  const dirty = edits !== undefined || points.length > 0;
  if (taskId !== undefined && index < 0) return <p>Преподаватель исключил это изображение. Ответ не перенесён на другой файл.{" "}
    <button onClick={() => move(0)}>Открыть текущий набор</button></p>;
  if (!task) return <p>Преподаватель ещё не добавил изображения.</p>;
  if (!query.data) return <p role={query.isError ? "alert" : "status"}>{query.isError ? "Не удалось получить разметку." : "Загрузка…"}</p>;

  function move(next: number) {
    if (dirty && !window.confirm("Перейти без сохранения разметки?")) return;
    setEdits(undefined);
    setPoints([]);
    select(-1);
    setTaskId(course.tasks[next]);
    setMessage("");
  }

  function add(shape: object) {
    setTaskId(task);
    const item = { type: tag, value: { ...shape, [tag]: [label] } };
    setEdits([...items, item]);
    setPoints([]);
    setMessage("");
  }

  function startDrag(event: React.PointerEvent<SVGElement>, handle: number) {
    if (busy || learner || selected < 0 || !event.isPrimary || event.button !== 0) return;
    event.preventDefault();
    event.currentTarget.setPointerCapture(event.pointerId);
    setTaskId(task);
    drag.current = { id: event.pointerId, handle, x: event.clientX, y: event.clientY, value: items[selected].value };
  }

  function adjust(event: React.PointerEvent<SVGSVGElement>) {
    const start = drag.current;
    if (!start || event.pointerId !== start.id || busy || learner) return;
    const rect = event.currentTarget.getBoundingClientRect();
    const value = reshape(start.value, start.handle, 100 * (event.clientX - start.x) / rect.width,
      100 * (event.clientY - start.y) / rect.height);
    setEdits(items.map((item, i) => i === selected ? { ...item, value } : item));
    setMessage("");
  }

  function mark(event: React.MouseEvent<HTMLDivElement>) {
    if (!course.kind || learner || busy || selected >= 0) return;
    setTaskId(task);
    const rect = event.currentTarget.getBoundingClientRect();
    const clamp = (n: number) => Math.min(100, Math.max(0, n));
    const point: Point = [clamp(100*(event.clientX-rect.left)/rect.width), clamp(100*(event.clientY-rect.top)/rect.height)];
    place(point);
  }

  function place(point: Point) {
    setTaskId(task);
    if (course.kind === 1 && points.length) {
      const [x, y] = points[0];
      if (x !== point[0] && y !== point[1]) add({ x: Math.min(x,point[0]), y: Math.min(y,point[1]),
        width: Math.abs(x-point[0]), height: Math.abs(y-point[1]) });
    } else setPoints([...points, point]);
  }

  async function submit() {
    if (!items.length && !window.confirm("Очистить свою разметку этого изображения?")) return;
    setBusy(true);
    if (await save({ action: "answer", project: course.id, task, result: items })) {
      await query.refetch();
      setEdits(undefined);
      select(-1);
      setMessage("Сохранено");
    }
    setBusy(false);
  }

  return <div className="school-editor">
    <div className="vl-line">
      <button disabled={busy || !index} onClick={() => move(index-1)}>← Назад</button>
      <b>Изображение {index+1} из {course.tasks.length}</b>
      <button disabled={busy || index+1 >= course.tasks.length} onClick={() => move(index+1)}>Далее →</button>
    </div>
    {selected >= 0 && !learner && <div className="vl-line">
      <p>Потяните за область для переноса или за точку для изменения формы.</p>
      <button disabled={busy} onClick={() => select(-1)}>К рисованию</button>
    </div>}
    {!learner && selected < 0 && <p>{["Выбери класс изображения.", "Выбери класс и укажи два противоположных угла рамки.",
      "Выбери класс, отметь вершины и замкни полигон."][course.kind]}</p>}
    {!learner && selected < 0 && course.kind !== 0 && <select aria-label="Класс области" value={label} onChange={(e) => setLabel(e.target.value)}>
      {course.labels.map(name => <option key={name}>{name}</option>)}
    </select>}
    {!learner && course.kind !== 0 && <details className="vl-coordinates" key={task + ":" + selected}>
      <summary>Координаты с клавиатуры</summary>
      <p>Укажите X слева и Y сверху в процентах от размера изображения, от 0 до 100.</p>
      {(selected < 0 ? [[50, 50]] : anchors(items[selected].value)).map(([x, y], i) =>
        <form className="vl-line" key={i} onSubmit={e => {
          e.preventDefault();
          if (busy) return;
          const values = new FormData(e.currentTarget);
          const point: Point = [Number(values.get("x")), Number(values.get("y"))];
          if (selected < 0) place(point);
          else {
            const value = reshape(items[selected].value, i, point[0] - x, point[1] - y);
            setEdits(items.map((item, n) => n === selected ? { ...item, value } : item));
          }
        }}>
          <label>X · точка {i+1}<input key={x} name="x" type="number" min="0" max="100" step="any" required defaultValue={x} /></label>
          <label>Y · точка {i+1}<input key={y} name="y" type="number" min="0" max="100" step="any" required defaultValue={y} /></label>
          <button type="submit" disabled={busy}>{selected < 0 ? "Добавить точку" : "Применить точку " + (i+1)}</button>
        </form>)}
      {selected >= 0 && <p role="status">Редактирование области {selected+1}</p>}
    </details>}
    <div className="school-picture" onClick={mark} style={{ touchAction: selected >= 0 ? "none" : "auto" }}>
      <img key={task} src={"/visionlab/school/" + course.id + "/images/" + task + "/"} alt={"Задание " + (index+1)} draggable={false} />
      <svg aria-hidden="true" viewBox="0 0 100 100" preserveAspectRatio="none" onPointerMove={adjust}
        onPointerUp={() => { drag.current = null; }} onPointerCancel={() => { drag.current = null; }}
        onLostPointerCapture={() => { drag.current = null; }}>
        {selected >= 0 && items[selected] && <g className="vl-edit-region">
          <polygon points={anchors(items[selected].value).map(p => p.join(",")).join(" ")}
            onPointerDown={e => startDrag(e, -1)} fill="#6554fa55" stroke="#3827cf" strokeWidth=".6" />
          {anchors(items[selected].value).map(([x, y], i) =>
            <circle key={i} cx={x} cy={y} r="1.7" fill="white" stroke="#3827cf" strokeWidth=".55"
              onPointerDown={e => startDrag(e, i)} />)}
        </g>}
        {items.map(({ value: v }, i) => i === selected ? null : <g key={i} stroke={i%2 ? "#fd8831" : "#1ed9b3"} strokeWidth=".55" fill="#5147df33">
          {course.kind === 1 && <rect x={v.x} y={v.y} width={v.width} height={v.height} />}
          {course.kind === 2 && <polygon points={v.points.map((p: Point) => p.join(",")).join(" ")} />}
        </g>)}
        <polyline stroke="#f08c22" strokeWidth=".6" fill="none" points={points.map(p => p.join(",")).join(" ")} />
        {points.map(([x,y],i) => <circle key={i} cx={x} cy={y} r=".9" fill="#f08c22" />)}
      </svg>
    </div>
    {!learner && course.kind !== 0 && <span role="status" className="vl-point-status">
      {points.length > 0 && `Точек — ${points.length}. Последняя точка X ${Number(points[points.length - 1][0].toFixed(4))}%, Y ${Number(points[points.length - 1][1].toFixed(4))}%`}
    </span>}
    {!learner && !course.kind && <div className="vl-line">{course.labels.map(name =>
      <button key={name} disabled={busy} aria-pressed={items[0]?.value.choices[0] === name} className={items[0]?.value.choices[0] === name ? "vl-primary" : ""}
        onClick={() => { setTaskId(task); setEdits([{ type: tag, value: { choices: [name] } }]); setMessage(""); }}>{name}</button>)}</div>}
    {items.map((item, i) => <div key={i} className="vl-line school-row">
      <span>{i+1}. {item.value[tag][0]}</span>
      {course.kind !== 0 && <details className="vl-coordinates">
        <summary>Координаты области {i+1}</summary>
        <ol>
          {anchors(item.value).map(([x, y], vertex) =>
            <li key={vertex}>X {Number(x.toFixed(4))}%, Y {Number(y.toFixed(4))}%</li>)}
        </ol>
      </details>}
      {!learner && course.kind !== 0 && (selected === i ?
        <select aria-label={"Класс области " + (i+1)} disabled={busy} value={item.value[tag][0]}
          onChange={e => setEdits(items.map((it, n) => n === i ? { ...it, value: { ...it.value, [tag]: [e.target.value] } } : it))}>
          {course.labels.map(name => <option key={name}>{name}</option>)}
        </select> :
        <button disabled={busy || !!points.length} onClick={() => { setTaskId(task); select(i); }}>Изменить область {i+1}</button>)}
      {!learner && <button aria-label={"Убрать " + item.value[tag][0] + " · " + (i+1)} disabled={busy} onClick={() => { setTaskId(task); select(-1); setEdits(items.filter((_, n) => n !== i)); }}>Убрать</button>}
    </div>)}
    {learner ? <p>{items.length ? "Просмотр ответа" : "Ответа пока нет"}</p> :
      <div className="vl-line">
        {points.length > 0 && <button onClick={() => setPoints(points.slice(0,-1))}>Отменить точку</button>}
        {points.length >= 3 && <button onClick={() => add({ points })}>Замкнуть полигон</button>}
        <span role="status">{dirty ? "Есть несохранённые изменения" : message}</span>
        <button className="vl-primary" disabled={busy || !dirty || !!points.length} onClick={submit}>Сохранить ответ</button>
      </div>}
  </div>;
}
