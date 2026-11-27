/** Pure timeline derivations from an append-only event list. */

export interface EventRecord {
  seq: number;
  ts: number;
  type: string;
  run_id: string;
  step_id: string | null;
  attempt: number;
  payload: Record<string, unknown>;
}

export interface Segment {
  kind: "queued" | "running" | "retry_wait" | "failed" | "skipped" | "cancelled";
  start: number;
  end: number;
}

export interface Row {
  stepId: string;
  segments: Segment[];
}

const SEGMENT_KINDS: Segment["kind"][] = [
  "queued",
  "running",
  "retry_wait",
  "failed",
  "skipped",
  "cancelled",
];

function isSegmentKind(value: string): value is Segment["kind"] {
  return SEGMENT_KINDS.some((kind) => kind === value);
}

/** Derive one row per step from terminal and transition events. */
export function parseRows(events: EventRecord[]): Row[] {
  const rows = new Map<string, Row>();
  const active = new Map<string, Segment>();

  const touch = (stepId: string): Row => {
    let row = rows.get(stepId);
    if (!row) {
      row = { stepId, segments: [] };
      rows.set(stepId, row);
    }
    return row;
  };

  const close = (stepId: string, ts: number): void => {
    const segment = active.get(stepId);
    if (segment) {
      segment.end = ts;
      active.delete(stepId);
    }
  };

  for (const event of events) {
    if (!event.step_id) continue;
    const stepId = event.step_id;
    const row = touch(stepId);
    const kind = event.type.replace(/^step_/, "");
    if (event.type === "step_queued") {
      close(stepId, event.ts);
      const segment: Segment = { kind: "queued", start: event.ts, end: event.ts };
      row.segments.push(segment);
      active.set(stepId, segment);
    } else if (event.type === "step_started") {
      close(stepId, event.ts);
      const segment: Segment = { kind: "running", start: event.ts, end: event.ts };
      row.segments.push(segment);
      active.set(stepId, segment);
    } else if (event.type === "step_retry_scheduled") {
      close(stepId, event.ts);
      const segment: Segment = { kind: "retry_wait", start: event.ts, end: event.ts };
      row.segments.push(segment);
      active.set(stepId, segment);
    } else if (isSegmentKind(kind)) {
      close(stepId, event.ts);
      row.segments.push({ kind, start: event.ts, end: event.ts });
    }
  }

  const lastTs = events.length ? events[events.length - 1].ts : 0;
  for (const segment of active.values()) segment.end = lastTs;
  return Array.from(rows.values());
}

/** Count in-flight attempts after each event that reaches a unique seq. */
export function concurrentSeries(events: EventRecord[]): { seq: number; count: number }[] {
  let count = 0;
  const series: { seq: number; count: number }[] = [];
  for (const event of events) {
    if (event.type === "step_started") count += 1;
    if (
      event.type === "step_succeeded" ||
      event.type === "step_failed" ||
      event.type === "step_cancelled" ||
      event.type === "step_retry_scheduled"
    ) {
      count -= 1;
    }
    series.push({ seq: event.seq, count: Math.max(0, count) });
  }
  return series;
}
