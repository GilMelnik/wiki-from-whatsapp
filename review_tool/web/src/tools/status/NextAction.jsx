import { formatDateTime, JobLog, Ltr } from "@shell";

// What the owner learns on the status tool, for the selected artifact: does its step need to
// run, and what does a run cost. One note says why (which input changed and when, the failed
// run, the running one). The site starts no step: the owner runs it outside, by its command.

function changedInputs(artifact, byKey) {
  return artifact.stale_because
    .map((key) => {
      const input = byKey[key];
      return `“${input?.title ?? key}” (${formatDateTime(input?.edited_mtime ?? input?.mtime)})`;
    })
    .join(", ");
}

function why({ artifact, state, step, running, latest, byKey }) {
  if (state.kind === "running") {
    return { tone: "info", text: `${running.title} is running and rewriting this file. The view updates by itself when it finishes.` };
  }
  if (state.kind === "failed") {
    return { tone: "danger", text: `${changedInputs(artifact, byKey)} changed after this was made, and the last run of ${step.title} failed (exit code ${latest.exit_code}).` };
  }
  if (state.kind === "stale") {
    return { tone: "warning", text: `${changedInputs(artifact, byKey)} changed after this was made, so it does not reflect that yet.` };
  }
  if (state.kind === "missing") {
    return { tone: "plain", text: step ? `There is no file yet: ${step.title} makes it.` : "There is no file yet. No step here makes it; it comes from outside the pipeline." };
  }
  if (state.kind === "input") return { tone: "plain", text: "An input of the pipeline: no step here makes it." };
  return { tone: "success", text: "Up to date with everything it is made from. Nothing to run." };
}

function StepRun({ step, state }) {
  const needed = state.kind === "stale" || state.kind === "failed" || state.kind === "missing";
  return (
    <div className="space-y-2">
      {needed && (
        <p className="text-slate-700">
          A run of {step.title} processes only what changed and keeps your edits.
          {step.paid && " It makes paid API calls for the changed items."}
        </p>
      )}
      <p className="flex flex-wrap items-center gap-2 text-xs text-slate-500">
        {step.paid && <span className="badge badge-amber">Paid</span>}
        <span>
          Command: <Ltr className="break-all">{step.command}</Ltr>
        </span>
      </p>
    </div>
  );
}

export function NextAction({ artifact, state, step, running, latest, byKey }) {
  const note = why({ artifact, state, step, running, latest, byKey });
  const logId = running?.id ?? (state.kind === "failed" ? latest.id : null);
  return (
    <section className="space-y-3">
      <p className={`note note-${note.tone}`}>{note.text}</p>
      {step && state.kind !== "running" && <StepRun step={step} state={state} />}
      {logId && <JobLog jobId={logId} className="max-h-72" />}
    </section>
  );
}
