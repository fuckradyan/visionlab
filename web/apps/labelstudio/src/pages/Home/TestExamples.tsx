import { useState } from "react";
import { useQuery } from "@tanstack/react-query";

type Box = { box: number[]; label: string; score?: number };
type Example = {
  image: string; number: number; expected?: string; predicted?: string; confidence?: number;
  targets?: Box[]; boxes?: Box[]; targetMask?: string; mask?: string;
};
type Report = { samples: Example[]; colors: string[]; labels: string[] };

function Frame({ image, title, mask, boxes, prediction = false, opacity = 1 }: {
  image: string; title: string; mask?: string; boxes?: Box[]; prediction?: boolean; opacity?: number;
}) {
  return <figure>
    <figcaption>{title}</figcaption>
    <div className="vl-frame">
      <img src={image} alt={title} />
      {mask && <img className="vl-layer" src={mask} alt="Маска" style={{ opacity }} />}
      {boxes?.map(({ box: [x, y, r, b], label }, i) => <span key={i} title={label}
        className={prediction ? "vl-region predicted" : "vl-region"}
        style={{ left: x*100+"%", top: y*100+"%", width: (r-x)*100+"%", height: (b-y)*100+"%" }}>
        <b>{i+1}</b>
      </span>)}
    </div>
    {boxes && <small>{boxes.length ? boxes.map((o, i) =>
      (i+1) + ". " + o.label + (o.score == null ? "" : " (" + Math.round(100*o.score) + "%)")).join(" · ") : "Объектов не найдено"}</small>}
  </figure>;
}

export function TestExamples({ url }: { url: string }) {
  const [index, setIndex] = useState(0);
  const [opacity, setOpacity] = useState(55);
  const query = useQuery({
    queryKey: ["visionlab-examples", url],
    queryFn: async (): Promise<Report> => {
      const result = await fetch(url);
      if (!result.ok) throw new Error();
      return result.json();
    },
    staleTime: Infinity, retry: 1,
  });
  if (query.isError) return <p role="alert">Примеры не загрузились. <button onClick={() => query.refetch()}>Повторить</button></p>;
  if (!query.data) return <p>Загружаем примеры из тестовой выборки…</p>;
  const { samples, labels, colors } = query.data;
  const item = samples[index];
  if (!item) return <p>Нет сохранённых примеров.</p>;
  return <div className="vl-report vl-examples">
    <h3>Примеры из тестовой выборки</h3>
    <div className="vl-line">{samples.map((sample, i) => <button key={sample.number} aria-pressed={i === index}
      className={i === index ? "vl-primary" : ""} onClick={() => setIndex(i)}>Изображение {sample.number}</button>)}</div>
    {item.expected && <div className="vl-frames">
      <Frame image={item.image} title="Исходное изображение" />
      <div><p>Эталон · <strong>{item.expected}</strong></p><p>Прогноз · <strong>{item.predicted}</strong></p>
        <p>Уверенность · {((item.confidence ?? 0)*100).toFixed(1)}%</p>
        <b>{item.expected === item.predicted ? "Класс определён верно" : "Ошибка классификации"}</b></div>
    </div>}
    {item.targets && <div className="vl-frames">
      <Frame image={item.image} title="Эталон" boxes={item.targets} />
      <Frame image={item.image} title="Прогноз" boxes={item.boxes} prediction />
    </div>}
    {item.mask && <>
      <div className="vl-frames">
        <Frame image={item.image} title="Исходное изображение" />
        <Frame image={item.image} title="Эталонная маска" mask={item.targetMask} opacity={opacity/100} />
        <Frame image={item.image} title="Прогноз модели" mask={item.mask} opacity={opacity/100} />
      </div>
      <label>Непрозрачность масок · {opacity}%
        <input type="range" min={0} max={100} value={opacity} onChange={e => setOpacity(Number(e.target.value))} />
      </label>
      <div className="vl-line">{labels.map((label, i) => <span key={label}>
        <i style={{ backgroundColor: colors[i] }} />{label}</span>)}</div>
    </>}
  </div>;
}
