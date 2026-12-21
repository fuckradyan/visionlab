import { useEffect, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { schoolApi, type Course, type Save } from "./schoolApi";

type Asset = { id: number; name: string; excluded: boolean; answers: number; size: number | null };
type Result = { name: string; status: "added" | "duplicate" | "error"; message: string };
type Report = { total: number; valid: number; errors: string[]; warnings: string[];
  counts: Record<string, number>; sizes: { train?: number; validation?: number; test?: number } };

const statuses = { added: "Добавлено", duplicate: "Дубликат", error: "Ошибка" };

export function DatasetPanel({ course, save, refresh }: { course: Course; save: Save; refresh: () => Promise<unknown> }) {
  const [results, setResults] = useState<Result[]>([]);
  const [total, setTotal] = useState(0);
  const [busy, setBusy] = useState(false);
  const [filter, setFilter] = useState("active");
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(0);
  const stop = useRef(false);
  useEffect(() => () => { stop.current = true; }, []);
  const inventory = useQuery({
    queryKey: ["vision-files", course.id, course.tasks],
    queryFn: () => schoolApi<{ files: Asset[] }>("?project=" + course.id + "&files=1"),
    retry: 1,
  });
  const files = inventory.data?.files ?? [];
  const matches = files.filter(f => (filter === "excluded") === f.excluded &&
    (f.name.toLowerCase().includes(search.trim().toLowerCase()) || String(f.id) === search.trim()));
  const last = Math.max(0, Math.ceil(matches.length/8)-1);
  const current = Math.min(page, last);

  async function upload(batch: File[]) {
    stop.current = false;
    setBusy(true);
    setTotal(batch.length);
    setResults([]);
    const done: Result[] = [];
    for (const file of batch) {
      if (stop.current) break;
      try {
        if (file.size > 8 * 1024 ** 2) throw new Error("Размер превышает 8 МБ.");
        const form = new FormData();
        form.append("project", String(course.id));
        form.append("images", file);
        const answer = await schoolApi<{files: Result[]}>("", form);
        done.push(answer.files[0]);
      } catch (e) {
        done.push({ name: file.name, status: "error", message: e instanceof Error ? e.message : "Сбой загрузки" });
      }
      setResults([...done]);
    }
    await Promise.all([inventory.refetch(), refresh()]);
    setBusy(false);
  }

  return <div className="vl-data">
    <h3>Набор изображений</h3>
    <p>PNG и JPEG до 8 МБ и 16 Мп. В активном наборе до 500 изображений и 64 МБ.</p>
    <label>Добавить изображения · PNG или JPEG
      <input type="file" accept="image/png,image/jpeg" multiple disabled={busy} onChange={e => {
        const batch = Array.from(e.target.files ?? []);
        e.target.value = "";
        if (batch.length) void upload(batch);
      }} />
    </label>
    {total > 0 && <div className="vl-import">
      <div className="vl-line">
        <b role="status">{busy ? "Обработка" : results.length === total ? "Импорт завершён" : "Импорт остановлен"} · {results.length} из {total}</b>
        {busy && <button onClick={() => { stop.current = true; }}>Остановить после файла</button>}
      </div>
      <progress aria-label="Прогресс импорта" max={total} value={results.length} />
      <p>Добавлено — {results.filter(r => r.status === "added").length} · Дубликаты — {results.filter(r => r.status === "duplicate").length} · Ошибки — {results.filter(r => r.status === "error").length}</p>
      <details open={!busy && results.some(r => r.status !== "added")}>
        <summary>Отчёт по файлам</summary>
        <div className="vl-file-log">{results.map((r, i) => <p key={i}>
          <b>{r.name}</b> · {r.status !== "added" && statuses[r.status] + " · "}{r.message}
        </p>)}</div>
      </details>
    </div>}
    <details>
      <summary>Управление изображениями · в наборе {files.filter(f => !f.excluded).length} · исключено {files.filter(f => f.excluded).length}</summary>
      <p>Исключённые файлы и разметка сохраняются. Изменения влияют только на следующие запуски.</p>
      <div className="vl-line">
        <label>Список<select value={filter} onChange={e => { setFilter(e.target.value); setPage(0); }}>
          <option value="active">В наборе</option><option value="excluded">Исключённые</option>
        </select></label>
        <label>Имя или номер файла<input type="search" value={search} onChange={e => { setSearch(e.target.value); setPage(0); }} /></label>
      </div>
      {inventory.isError ? <p role="alert">Список недоступен. <button onClick={() => inventory.refetch()}>Повторить</button></p> :
        inventory.isLoading ? <p>Загрузка…</p> : !matches.length && <p>В этом списке нет изображений.</p>}
      {matches.slice(current*8, current*8+8).map(f => <div key={f.id} className="vl-line school-row">
        <div><b>№ {f.id} · {f.name}</b><br /><small>Ответов — {f.answers}{f.size != null && " · " + Math.ceil(f.size/1024) + " КБ"}</small></div>
        <a href={"/visionlab/school/" + course.id + "/images/" + f.id + "/"} target="_blank" rel="noreferrer">Открыть</a>
        <button disabled={busy} onClick={async () => {
          if (!f.excluded && !window.confirm("Исключить «" + f.name + "» из набора? Ответы сохранятся.")) return;
          if (await save({ action: "exclude", project: course.id, task: f.id, excluded: !f.excluded })) await inventory.refetch();
        }}>{f.excluded ? "Вернуть" : "Исключить"}</button>
      </div>)}
      {last > 0 && <div className="vl-line">
        <button disabled={!current} onClick={() => setPage(current-1)}>Назад</button>
        <span>{current+1} из {last+1}</span>
        <button disabled={current === last} onClick={() => setPage(current+1)}>Далее</button>
      </div>}
    </details>
  </div>;
}

export function QualityReport({ report }: { report: Report }) {
  return <div className="vl-data">
    <strong>{report.errors.length ? "Исправьте данные до запуска" : "Набор готов к обучению"} · {report.valid} из {report.total}</strong>
    <p>Изображения по классам</p>
    {Object.entries(report.counts).map(([name, count]) => <div key={name} className="vl-class-count">
      <span>{name}</span><progress aria-label={name} value={count} max={report.total || 1} /><b>{count}</b>
    </div>)}
    {report.sizes.train != null && <p>Обучение — {report.sizes.train} · Валидация — {report.sizes.validation} · Тест — {report.sizes.test}</p>}
    {report.warnings.map(w => <p className="vl-caution" key={w}>{w}</p>)}
    {!!report.errors.length && <div className="vl-file-log" role="alert">{report.errors.map((e, i) => <p key={i}>{e}</p>)}</div>}
  </div>;
}

export function useQuality(course: Course | undefined, size: number) {
  return useQuery({
    queryKey: ["vision-quality", window.APP_SETTINGS?.user?.id, course?.id, course?.tasks, course?.done,
      course?.smallSample, course?.imbalance, size],
    queryFn: () => schoolApi<Report>("?project=" + course?.id + "&quality=1&size=" + size),
    enabled: !!course, retry: false, refetchOnWindowFocus: false, refetchOnMount: "always",
  });
}
