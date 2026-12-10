# Saved request confirmation

The conversation now shows pending request cards sourced from `/api/chats/{cid}/pending-actions`. The endpoint uses the existing student session and chat ownership guard. Cards show saved course, credit, timing or full simulated payment details; no language-model output is parsed into executable actions.

Confirm and cancel buttons recheck the request status, reject stale chat selections and prevent duplicate clicks while a submission is pending. They use the existing chat commands, so the coordinator, audit trail, atomic confirmation, cancellation and idempotency rules remain in force. Existing typed confirmation commands continue to work.

Registration, edits, payments and section changes read the saved result before returning success. Failed verification raises inside the transaction and rolls back the attempted change. Tests simulate ignored database writes for all four operations.

Dialogue improvements preserve the outgoing course when choosing a replacement by ordinal (for example `بدلها بالتانية`). A correction such as `لا قصدي الجبر` replaces a pending reviewed course and invalidates the previous confirmation reference. Ambiguous references still require clarification, and cancelled/completed requests are not revived.

Validation: Python unittest suite; `node --check web/app.js`; `node tests/test_pending_actions.js` checks duplicate clicks, expired requests, chat switching and cancellation with a small DOM fixture.
