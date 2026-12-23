import { useUpdatePageTitle } from "@humansignal/core";
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useLocation } from "react-router-dom";
import { useAPI } from "../../providers/ApiProvider";
import { CreateProject } from "../CreateProject/CreateProject";
import type { Page } from "../types/Page";
import { Workspace } from "./Workspace";
import "./VisionLab.css";

const size = 8;
type Projects = { results: APIProject[]; count: number };

export const HomePage: Page = () => {
  const api = useAPI();
  const [creating, setCreating] = useState(false);
  const params = new URLSearchParams(useLocation().search);
  const page = Math.max(1, Number.parseInt(params.get("page") ?? "", 10) || 1);
  const id = Number(params.get("project"));
  useUpdatePageTitle("Лаборатория");

  const list = useQuery({
    queryKey: ["visionlab-projects", page],
    queryFn: () => api.callApi<Projects>("projects", { params: { page_size: size, page } }),
    refetchOnMount: "always",
  });
  const projects = list.data?.results ?? [];
  const selected = id ? projects.find((p) => p.id === id) : projects[0];
  const detail = useQuery({
    queryKey: ["visionlab-project", id],
    enabled: Boolean(id && !selected && list.isSuccess),
    queryFn: () => api.callApi<Projects>("projects", { params: { ids: String(id), page_size: 1 } }),
    refetchOnMount: "always",
  });
  const project = selected ?? detail.data?.results?.find((p) => p.id === id);
  const url = (projectId: number) => "/?page=" + page + "&project=" + projectId;
  const visible = project && !selected ? [project, ...projects] : projects;

  return (
    <main className="vl">
      <header className="vl-line">
        <h1>Учебная лаборатория компьютерного зрения</h1>
        {(window.APP_SETTINGS as { schoolRole?: string }).schoolRole === "admin" &&
          <a className="vl-button" data-external="true" href="/?school=1">Учебные кабинеты</a>}
        <button type="button" className="vl-primary" onClick={() => setCreating(true)}>+ Создать проект</button>
      </header>
      {list.isLoading ? <p>Загружаем проекты…</p> : list.isError || !list.data?.results ? (
        <section>Не удалось загрузить проекты. <button type="button" onClick={() => list.refetch()}>Повторить</button></section>
      ) : (
        <div className="vl-grid">
          <aside>
            <h3>Проекты · {list.data.count}</h3>
            {visible.map((item) => (
              <Link key={item.id} to={url(item.id)} aria-current={item.id === project?.id ? "page" : undefined}>
                <b>{item.title}</b>
                <small>Готово {item.finished_task_number ?? 0} из {item.task_number ?? 0}</small>
              </Link>
            ))}
            <div className="vl-line">
              {page > 1 && <Link to={"/?page=" + (page - 1)}>← Назад</Link>}
              {page * size < list.data.count && <Link to={"/?page=" + (page + 1)}>Далее →</Link>}
            </div>
          </aside>
          {project ? (
            <Workspace key={project.id} project={project} stage={params.get("stage") ?? ""} url={url(project.id)} />
          ) : id ? (
            <section>{detail.isLoading ? "Загрузка…" : "Проект недоступен."} <Link to="/">К списку проектов</Link></section>
          ) : (
            <section><h2>Первый проект</h2><p>Создайте проект, загрузите изображения и выберите шаблон разметки.</p></section>
          )}
        </div>
      )}
      {creating && <CreateProject onClose={() => setCreating(false)} />}
    </main>
  );
};

HomePage.title = "Главная";
HomePage.path = "/";
HomePage.exact = true;
