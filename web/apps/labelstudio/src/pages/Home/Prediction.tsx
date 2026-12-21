import { useState } from "react";

type PredictionResult = {
  preview: string;
  mask?: string;
  items: { label: string; score: number; color?: string; area?: number; box?: number[] }[];
};

const percent = (n: number) => (100 * n).toFixed(1) + "%";

export function Prediction({ url, task }: { url: string; task: number }) {
  const [result, setResult] = useState<PredictionResult>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function predict(file?: File) {
    setResult(undefined);
    setError("");
    if (!file) return;
    if (file.size > 8 * 1024 * 1024) {
      setError("Размер файла превышает 8 МБ.");
      return;
    }
    const form = new FormData();
    form.append("image", file);
    const token = document.querySelector<HTMLInputElement>("input[name=csrfmiddlewaretoken]")?.value;
    setBusy(true);
    try {
      const response = await fetch(url, { method: "POST", headers: { "X-CSRFToken": token ?? "" }, body: form });
      if (!response.headers.get("content-type")?.includes("application/json")) {
        throw new Error("Проверьте доступность сервиса и вход в аккаунт.");
      }
      const data = await response.json();
      if (!response.ok) throw new Error(data.error ?? "Не удалось выполнить проверку.");
      setResult(data);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Ошибка проверки.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="vl-prediction">
      <h3>Проверить модель на своём изображении</h3>
      <p>PNG, JPEG или WebP до 8 МБ и 16 Мп. Изображение не добавляется в проект.</p>
      <input type="file" accept="image/png,image/jpeg,image/webp" disabled={busy}
        aria-label="Изображение для проверки"
        onChange={(e) => { predict(e.target.files?.[0]); e.target.value = ""; }} />
      {busy && <p role="status">Модель обрабатывает изображение…</p>}
      {error && <p role="alert">{error}</p>}
      {result && <>
        <div className="vl-preview">
          <img src={result.preview} alt="Загруженное изображение" />
          {result.mask && <img className="vl-mask" src={result.mask} alt="Предсказанная маска" />}
          {result.items.map(({ box, label }, i) => box && (
            <div className="vl-box" key={i} style={{
              left: percent(box[0]), top: percent(box[1]),
              width: percent(box[2] - box[0]), height: percent(box[3] - box[1]),
            }}><span>{i + 1} · {label}</span></div>
          ))}
        </div>
        {result.items.length === 0 ? <p>Модель не нашла объектов.</p> : <>
          <strong>{["Классы по уверенности модели", "Найденные объекты", "Классы маски"][task]}</strong>
          {result.items.map((item, i) => (
            <div className="vl-line vl-score" key={i}>
              <span>{item.color && <i style={{ backgroundColor: item.color }} />}
                {task === 1 && (i + 1) + ". "}{item.label}</span>
              {item.area != null && <span>Площадь {percent(item.area)}</span>}
              <b>{task === 2 ? "Средняя уверенность" : "Уверенность"} {percent(item.score)}</b>
            </div>
          ))}
          <small>Оценки модели зависят от обучающей выборки. Демомодель знает только круги и квадраты.</small>
        </>}
      </>}
    </section>
  );
}
