import type { WidgetProps } from "@eos/ui-kit";
import { getResultsSummaryReport } from "../api/client";
import { useWidgetData, WidgetStatus } from "./useWidgetData";

/** The pass rate as the report gives it (0 to 100), without a trailing ".0". */
export function percent(value: number): string {
  return `${Math.round(value * 10) / 10}%`;
}

/**
 * examinations.results-summary on the Department Admin dashboard: for the latest cycle with published results, each course
 * offering's candidates, pass rate and grade distribution (GET /reports/results-summary).
 */
export function ResultsSummary(_props: WidgetProps) {
  const load = useWidgetData((signal) => getResultsSummaryReport(signal));
  const report = load.state === "ready" ? load.data : null;
  return (
    <WidgetStatus load={load} empty={report && report.items.length === 0 ? "No published results yet." : null}>
      {report && (
        <ul className="eos-exam__results" aria-label="Results by course">
          {report.items.map((c) => (
            <li key={c.course_offering_id} className="eos-exam__result">
              <strong>{c.course_code ? `${c.course_code} · ${c.course_title ?? ""}`.trim() : "Course"}</strong>
              <span>
                {c.candidates} {c.candidates === 1 ? "candidate" : "candidates"} · {percent(c.pass_rate)} passed
              </span>
              <span className="eos-exam__muted">
                {c.grade_distribution.map((g) => `${g.grade} ${g.count}`).join(" · ") || "No grades"}
              </span>
            </li>
          ))}
        </ul>
      )}
    </WidgetStatus>
  );
}
