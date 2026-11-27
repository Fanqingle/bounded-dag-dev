/** Debug panel: run plans, replay events, and render timeline views. */

import { concurrentSeries, parseRows, type EventRecord } from "./timeline";

interface Snapshot {
  run_id: string;
  status: string;
  n: number;
  steps: { id: string; state: string; attempts: number; next_attempt_at: number | null }[];
  final_text: string | null;
  last_seq: number;
}

const plan = document.querySelector<HTMLTextAreaElement>("#plan")!;
const errors = document.querySelector<HTMLDivElement>("#errors")!;
const nInput = document.querySelector<HTMLInputElement>("#n")!;
const nValue = document.querySelector<HTMLSpanElement>("#n-value")!;
interface ToolControl {
  tool: string;
  latency: HTMLInputElement;
  latencyValue: HTMLSpanElement;
  failure: HTMLInputElement;
  failureValue: HTMLSpanElement;
}

const toolControls: ToolControl[] = ["search", "summarize", "generate_image"].map(
  (tool) => ({
    tool,
    latency: byId<HTMLInputElement>(`#${tool}-latency`),
    latencyValue: byId<HTMLSpanElement>(`#${tool}-latency-value`),
    failure: byId<HTMLInputElement>(`#${tool}-failure`),
    failureValue: byId<HTMLSpanElement>(`#${tool}-failure-value`),
  }),
);
const chart = document.querySelector<HTMLCanvasElement>("#chart")!;
const timeline = document.querySelector<HTMLDivElement>("#timeline")!;
const eventBody = document.querySelector<HTMLTableSectionElement>("#events")!;

let runId = "";
let source: EventSource | null = null;
let events: EventRecord[] = [];
let lastSeq = 0;

function byId<T extends Element>(selector: string): T {
  const element = document.querySelector<T>(selector);
  if (!element) throw new Error(`missing element ${selector}`);
  return element;
}

function setError(message: string): void {
  errors.textContent = message;
}

function updateLabels(): void {
  nValue.textContent = nInput.value;
  for (const control of toolControls) {
    control.latencyValue.textContent = control.latency.value;
    control.failureValue.textContent = `${control.failure.value}%`;
  }
}

nInput.addEventListener("input", updateLabels);
for (const control of toolControls) {
  control.latency.addEventListener("input", updateLabels);
  control.failure.addEventListener("input", updateLabels);
}
updateLabels();

byId<HTMLButtonElement>("#load").addEventListener("click", async () => {
  const response = await fetch("/api/example");
  const example = await response.json();
  plan.value = JSON.stringify(example, null, 2);
  setError("");
});

function buildRequest(): unknown {
  const request = JSON.parse(plan.value);
  request.n = Number(nInput.value);
  request.tools = request.tools ?? {};
  for (const control of toolControls) {
    request.tools[control.tool] = {
      latency_ms: Number(control.latency.value),
      failure_rate: Number(control.failure.value) / 100,
    };
  }
  request.time_scale = 1.0;
  return request;
}

function renderEvents(): void {
  eventBody.textContent = "";
  for (const event of events) {
    const row = document.createElement("tr");
    for (const value of [event.seq, event.type, event.step_id ?? "-", event.attempt]) {
      const cell = document.createElement("td");
      cell.textContent = String(value);
      row.appendChild(cell);
    }
    eventBody.appendChild(row);
  }
}

function renderTimeline(): void {
  timeline.textContent = "";
  const rows = parseRows(events);
  const start = Math.min(...rows.flatMap((row) => row.segments.map((s) => s.start)), 0);
  const end = Math.max(...rows.flatMap((row) => row.segments.map((s) => s.end)), start + 1);
  const span = Math.max(1, end - start);
  for (const row of rows) {
    const wrapper = document.createElement("div");
    wrapper.className = "row";
    const label = document.createElement("span");
    label.textContent = row.stepId;
    const track = document.createElement("div");
    track.className = "track";
    for (const segment of row.segments) {
      const block = document.createElement("div");
      block.className = `seg ${segment.kind}`;
      block.style.left = `${((segment.start - start) / span) * 100}%`;
      block.style.width = `${Math.max(1, ((segment.end - segment.start) / span) * 100)}%`;
      track.appendChild(block);
    }
    wrapper.append(label, track);
    timeline.appendChild(wrapper);
  }
}

function renderChart(): void {
  const context = chart.getContext("2d");
  if (!context) return;
  const width = chart.width;
  const height = chart.height;
  context.clearRect(0, 0, width, height);
  const series = concurrentSeries(events);
  const baseline = Number(nInput.value);
  const maxCount = Math.max(baseline, ...series.map((point) => point.count), 1);

  context.setLineDash([5, 5]);
  context.strokeStyle = "#ef4444";
  context.beginPath();
  context.moveTo(0, height - (baseline / maxCount) * (height - 20));
  context.lineTo(width, height - (baseline / maxCount) * (height - 20));
  context.stroke();
  context.setLineDash([]);

  context.strokeStyle = "#2563eb";
  context.beginPath();
  series.forEach((point, index) => {
    const x = series.length === 1 ? 0 : (index / (series.length - 1)) * width;
    const y = height - (point.count / maxCount) * (height - 20);
    if (index === 0) context.moveTo(x, y);
    else context.lineTo(x, y);
  });
  context.stroke();
}

function render(): void {
  renderEvents();
  renderTimeline();
  renderChart();
}

function acceptEvent(event: EventRecord): void {
  if (event.seq <= lastSeq) return;
  lastSeq = event.seq;
  events.push(event);
  render();
}

async function recover(runIdentifier: string): Promise<void> {
  const response = await fetch(`/api/runs/${runIdentifier}`);
  if (!response.ok) return;
  const snapshot = (await response.json()) as Snapshot;
  setError(`Reconnected at seq ${snapshot.last_seq}; status ${snapshot.status}`);
}

function connect(): void {
  if (!runId) return;
  source = new EventSource(`/api/runs/${runId}/events`);
  source.onmessage = (message) => {
    const data = JSON.parse(message.data) as EventRecord;
    acceptEvent(data);
  };
  source.onerror = () => {
    void recover(runId);
  };
}

byId<HTMLButtonElement>("#run").addEventListener("click", async () => {
  try {
    const body = buildRequest();
    const response = await fetch("/api/runs", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    if (!response.ok) {
      const result = await response.json();
      setError(JSON.stringify(result.errors ?? result, null, 2));
      return;
    }
    const result = (await response.json()) as { run_id: string };
    source?.close();
    events = [];
    lastSeq = 0;
    runId = result.run_id;
    render();
    connect();
    setError("");
  } catch (error) {
    setError(String(error));
  }
});

byId<HTMLButtonElement>("#cancel").addEventListener("click", async () => {
  if (!runId) return;
  await fetch(`/api/runs/${runId}/cancel`, { method: "POST" });
});

render();
