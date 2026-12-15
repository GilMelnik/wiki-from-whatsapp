import { useBanner } from "./Banner.jsx";
import { artifactNotice, LOG_ACTION } from "./jobState.js";
import { openJobPanel, useJobs } from "./jobs.js";
import { useArtifactStatus } from "./serverState.js";

// Automatic notices for every tool, from its `reads` and `writes` alone (no tool code):
// - an artifact it reads is older than one of its inputs → which input changed and when, and
//   the step that updates it (no button: the owner runs steps outside the site);
// - a step is rewriting an artifact it reads or writes → "running", saves blocked (the server
//   answers 423), log one click away;
// - a step is rewriting one of its inputs → wait for it;
// - the last run since the change failed → the banner stays, with the log.
// A tool lists in `quietStale` (its index.jsx entry) the artifacts whose "out of date, run
// the step" notice it words itself; for those only the other notices appear here.

function ArtifactBanner({ artifactKey, writes, quiet }) {
  const { byKey } = useArtifactStatus();
  const { stepsByArtifact, latestByStep, runningByArtifact } = useJobs();
  const step = stepsByArtifact[artifactKey];
  const artifact = byKey[artifactKey];
  const notice = artifactNotice({
    artifact,
    byKey,
    step,
    running: runningByArtifact[artifactKey],
    feeding: artifact?.upstream.map((key) => runningByArtifact[key]).find(Boolean),
    latest: step ? latestByStep[step.key] : undefined,
    writes,
    quiet,
  });
  const onAction = () => {
    if (notice?.action === LOG_ACTION) openJobPanel(notice.jobId);
  };
  useBanner(
    `shell.artifact.${artifactKey}`,
    notice && { tone: notice.tone, text: notice.text, actionLabel: notice.actionLabel, onAction }
  );
  return null;
}

/** One notice slot per artifact the tool reads or writes (rendered by the shell). */
export function StaleBanners({ tool }) {
  if (!tool) return null;
  const keys = [...new Set([...tool.reads, ...tool.writes])];
  return keys.map((key) => (
    <ArtifactBanner key={key} artifactKey={key} writes={tool.writes.includes(key)} quiet={tool.quietStale.includes(key)} />
  ));
}
