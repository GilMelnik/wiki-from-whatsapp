import { createContext, useContext, useState } from "react";
import { ClaimFacts, ConversationPart, conversationPath, Dialog, PanelState, Siblings, useResource } from "@shell";
import { api } from "./api.js";
import { CorrectionPanel } from "./CorrectionPanel.jsx";

// The claim dialog: "Conversation" on every claim row opens one claim in its conversation (the
// claim, where it is now, the messages of the conversation step 3 wrote it from with the
// ones it rests on marked, the other claims of that conversation and where they went, and a
// link into the Conversations tool: the shell's ClaimConversation.jsx, shared with the Claims
// tool), and the correction of the claim's wording (CorrectionPanel.jsx). It binds no key (the
// shell pauses the tool's shortcuts while a dialog is open, and Esc closes it). The provider wraps the tool once and holds the one dialog; a
// row opens it with its ConversationButton.

const Context = createContext(() => {});
// What the dialog follows: a step run or a save of the claims, the assignments or the
// conversations shows up while it is open.
const WATCH = ["claims", "entities", "assignments", "threads"];

export function ClaimConversationProvider({ overview, children }) {
  const [shortId, setShortId] = useState(null);
  return (
    <Context.Provider value={setShortId}>
      {children}
      {shortId && <ConversationDialog shortId={shortId} overview={overview} onClose={() => setShortId(null)} />}
    </Context.Provider>
  );
}

/** The button of a claim row; a click does not pick the row. */
export function ConversationButton({ shortId }) {
  const open = useContext(Context);
  return (
    <button
      type="button"
      className="btn btn-sm"
      title="The claim in the conversation it was written from, with the other claims of that conversation"
      onClick={(event) => {
        event.stopPropagation();
        open(shortId);
      }}
    >
      Conversation
    </button>
  );
}

function ConversationDialog({ shortId, overview, onClose }) {
  const answer = useResource(() => api.get(conversationPath(shortId)), [shortId], { watch: WATCH });
  const data = answer.data;
  return (
    <Dialog open title="The claim in its conversation" size="lg" onClose={onClose}>
      <PanelState loading={answer.loading} error={answer.error} hasData={Boolean(data)} onRetry={answer.reload}>
        {data && (
          <div className="space-y-5">
            <ClaimFacts claim={data.claim} row={data.row} overview={overview} />
            <CorrectionPanel answer={data} onSaved={answer.reload} />
            <ConversationPart answer={data} />
            <Siblings answer={data} overview={overview} />
          </div>
        )}
      </PanelState>
    </Dialog>
  );
}
