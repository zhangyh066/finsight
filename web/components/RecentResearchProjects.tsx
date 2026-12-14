"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import type { ResearchProjectSummary } from "../lib/api";
import { formatDate } from "../lib/format";
import { StatusBadge } from "./StatusBadge";

export function RecentResearchProjects({ refreshKey, activeRunId }: {
  refreshKey: string;
  activeRunId?: string;
}) {
  const [projects, setProjects] = useState<ResearchProjectSummary[]>([]);
  const [error, setError] = useState("");

  useEffect(() => {
    let cancelled = false;
    fetch("/api/research-projects", { cache: "no-store" })
      .then(async (response) => {
        const payload = await response.json();
        if (!response.ok) throw new Error(payload.error || "最近研究读取失败");
        if (!cancelled) setProjects((payload as ResearchProjectSummary[]).slice(0, 6));
      })
      .catch((caught) => {
        if (!cancelled) setError(caught instanceof Error ? caught.message : "最近研究读取失败");
      });
    return () => { cancelled = true; };
  }, [refreshKey]);

  return (
    <details className="card recent-projects" open={!activeRunId}>
      <summary>最近研究</summary>
      <p className="small muted">直接回到之前的任务、研究简报和 Artifact，不需要复制任何 ID。</p>
      {error && <div className="alert alert-error">{error}</div>}
      {!error && projects.length === 0 && <p className="small muted">还没有研究。输入企业代码和关心的问题，即可开始第一次研究。</p>}
      <div className="recent-project-list">
        {projects.map((project) => (
          <Link className="recent-project-item" href={`/research?run_id=${encodeURIComponent(project.project_id)}`} key={project.project_id}>
            <div className="recent-project-heading">
              <strong>{project.company_name}</strong>
              <StatusBadge status={project.status} />
            </div>
            <span>{project.question}</span>
            <small>{project.material_count} 份材料 · {formatDate(project.updated_at)}{project.artifact_count ? ` · ${project.artifact_count} 份 Artifact` : ""}</small>
          </Link>
        ))}
      </div>
    </details>
  );
}
