# Run Switchboard end-to-end tests with Claude Code

## Goal and boundaries

Reproduce a first-time user's experience. Follow the instructions actually presented by the website, Claude Code, connector setup, and Telegram. Do not fill gaps with implementation knowledge, coach the agent, invoke backend tools to rescue a flow, or silently work around missing instructions. Record an unclear, missing, or incorrect product instruction as a finding and stop the affected flow.

Obtain explicit user approval before any computer use, including inspecting apps, tabs, page state, or screenshots. Approval is limited to the stated activity. Also obtain action-time approval when required for security-sensitive access, such as granting a manager permission to manage a new Telegram bot. Distinguish these agent-policy pauses from product defects.

Respect the requested execution scope. In a guided run, perform only the steps explicitly authorized and stop for comments after them. Otherwise execute the authorized suite in order, stopping at blockers or required approvals.

Use connectors or HTTP requests for infrastructure readiness checks. Exercise the user flow through the user's browser, Claude desktop app, and Telegram Web. Read-only inspection of the bot's session may corroborate what reached it; never supply additional setup hints or corrective prompts to it.

Do not modify production, upgrade paid plans, invite unrelated contacts, or change privileges to bypass a failure. Do not record credentials, OAuth codes, login links containing secrets, group invite links, or unrelated private conversation contents.

## Inputs

Resolve these from the user's requested test environment and existing configuration before starting:

- Product website and target server's public HTTPS URL.
- Expected deployed commit, hosting service/workspace, and test manager bot.
- Setup and MCP URLs under the target server.
- User's Claude browser profile, Claude desktop app, and Telegram account.
- A fresh run identifier, distinct DM and group markers, and a dedicated group name.

Use a new Claude Code cloud session and newly created bot for each first-time onboarding run. Discover generated bot usernames and session identifiers from that run; never reuse previous results as test inputs or proof of readiness.

## Local result files

Keep this document generic. Never append dates, commits, environment-specific identifiers, results, or chronological run logs here.

Create a separate local Markdown report for every run, including incomplete or blocked runs. Default location: a sibling directory outside the repository, `<repository-parent>/switchboard-test/results/claude-code-e2e/`. Use `<YYYY-MM-DD_HH-mm-ss>_<timezone>.md` for the run's start time, adding a suffix on collision. Never overwrite another run. Keep reports on disk after completion; do not commit or publish them.

Update the current report as scenarios finish. Record only a concise results table, evidence needed to assess failures and passes, timing qualifications, coverage limits, and retained artifacts/cleanup. Do not keep a transcript of agent actions, approvals, user feedback, or the first guided run's history.

## 1. Check the environment

Read the target service and latest live deployment. Verify the intended commit, correct test environment, and requested free compute plan. Request:

- `/healthz`: HTTP 200 and `{"ok": true}`.
- `/.well-known/oauth-authorization-server`: HTTP 200; issuer, authorization, token, and registration URLs point to the test server.
- `/setup.md`: available and references the test server.

Allow up to 90 seconds per HTTP request for a free-service cold start. Record actual response times. Verify the current deployment's startup log identifies the test manager and accepted webhook registration. A temporary log-service failure may be retried once with a bounded startup time range; record an unresolved infrastructure blocker instead of calling the check passed.

Webhook registration is not proof of end-to-end delivery; verify that through onboarding and messages below.

## 2. Establish a clean connector state

Open `https://claude.ai/plugins` in the user's browser and choose **Show all: Your plugins**. Wait for the full list to load. Inspect both **Active** and all of **Not active**, checking connector names and server hostnames. The initial Plugins page shows only a subset, and an early render may omit entries.

Remove existing Switchboard MCP connectors within the authorized cleanup scope with **More actions → Remove → Delete**. Disconnecting is insufficient: inactive connectors still occupy their URLs. Leave unrelated plugins unchanged.

Reload, wait for full loading, and verify matching entries are absent. If onboarding later reports an existing connector URL, treat the clean-state check as invalid until resolved; do not misclassify it as a product regression or change URLs to bypass it.

## 3. Follow first-time onboarding

1. Open the product website and copy its visible setup prompt. Change only the setup URL to the test environment. Record the exact submitted prompt in the local report. If the clipboard read is empty despite a Copied indication, verify the visible text before manually entering it; record the limitation without declaring a confirmed website bug.
2. Open the user's Claude desktop app, choose **New**, and verify the new Claude Code session uses a **Cloud** environment. Submit the website prompt without extra guidance.
3. Read Claude's response and follow its connector setup link. In the observed interface the sequence is **Continue → Confirm and add → Connect**; verify the test URL and detected OAuth/automatic-registration defaults. Follow the actual visible flow if labels change. Do not invent a missing navigation step.
4. Select **Telegram** on Switchboard's sign-in page. If Chrome asks **Open Telegram Lite?**, choose **Cancel**, then **OPEN IN WEB**. Use Telegram Web version A. Follow the current login request, not an older message in the manager chat.
5. Choose **Create a new bot**, rather than reconnecting an existing one. Review the proposed bot details and manager identity. Complete required action-time access approval before **CREATE**. If Telegram opens the new bot chat with a **START** button, select it.
6. Read the bot's instructions. It must explicitly instruct the user to return to Claude Code and say `done`. If missing, record an onboarding bug and do not send `done` from prior knowledge. If present, return to the same cloud session and send exactly `done`.
7. Verify the connector is **Connected**, Claude reports Switchboard is running, and Telegram says the bot is ready/listening. Leave the bot's session open as instructed. Do not send a test DM until readiness is confirmed.

## 4. Verify a DM round trip

Send a natural message containing a fresh synthetic marker and simple arithmetic with a known answer, asking the bot to include both in its reply. Verify the outgoing message and final answer in the same bot DM.

Inspect the bot's session (the one setup ran in) without messaging it. Confirm the marker reached it in an `ANSWER` block for this bot. Independently confirm the actual Telegram reply; the session's delivery claim alone is insufficient.

Record expected versus actual content and time first observed. A typing indicator or placeholder is not a completed reply. Accessibility output describing a placeholder as unsupported/blank is not by itself proof of a visual defect; visually verify before making that claim.

## 5. Verify conversation continuity

In the same DM, ask for the earlier marker and a calculation using the previous answer without restating either. For example: **What was my test phrase, and what do you get if you add 8 to your previous answer?** Verify both are correct in Telegram. Do not supply hints or inject context through Claude Code.

## 6. Verify a dedicated group and context separation

Create a group containing only the owner and this run's bot. In Telegram Web A: **New Message → New Group**, search the exact bot username, select it, choose **Continue to Group Info**, enter a distinctive name, then **Create Group**. Wait for each screen to finish updating before acting. Do not select similarly named bots or unrelated people.

Read the bot's welcome instructions, then test:

- **Mention:** @mention the bot, ask for the private DM marker without revealing it, and ask a simple arithmetic question. Expect the group to lack the DM marker and answer the arithmetic correctly.
- **Reply:** right-click that bot answer, choose **Reply**, and verify the quoted target. Without an @mention, ask for a calculation based on the group answer and introduce a fresh group-only marker. Expect a correct reply in the group.
- **The owner's DM:** return to the original DM and ask for both the original DM marker and the group marker, without disclosing either. One session answers every chat, and the owner may ask about other chats in their own DM, so expect both. A second person's DM (if the run has one) must get neither.

These checks establish observable marker separation, not a full backend security audit.

## 7. Verify session controls

Open the bot menu and read the advertised commands. Select **/new — Start this chat over**. After the acknowledgment, ask for the earlier marker without restating it; expect it to be unavailable. Read-only inspection of the session may confirm a `NEW <key>` line came before the question.

For cancellation, request a long, harmless response with a distinctive completion marker. Once Telegram shows the request is active through typing or a Stop control, send `/stop`, advertised as **Stop the current task**. Verify a stopped acknowledgment, typing ends, and no completed long response arrives during a documented observation window of at least 30 seconds. Corroborate cancellation in the worker UI without sending it prompts if needed.

Record whether cancellation happened before output or mid-stream. Do not claim the inline Stop button, post-stop recovery, or mid-stream cancellation was tested unless actually exercised.

## 8. Finish the local report

Record the tested commit, environment, per-scenario passed/failed/blocked/not-run status, concise supporting evidence, failures, observation times, coverage limits, and retained artifacts. Separate test-preparation errors, infrastructure problems, agent-tool limitations, and confirmed product failures. A recovered preparation error does not make the run uninterrupted.

Keep timing honest: polling and UI-tool delays make time first observed different from exact delivery latency. No response-time pass/fail threshold is established by this procedure; report a still-pending response or blocker rather than inventing an SLA.

Preserve the connector, bot, group, sessions, and messages for review unless cleanup is explicitly authorized. Record any cleanup performed and artifacts left behind. Do not claim the bot's session remains available indefinitely just because it was left open.

End with a concise summary and a link to this run's local report. Update these instructions only with reusable procedural improvements, never run results.

## Coverage boundary

This suite covers first-time Telegram onboarding, DMs, continuity, group mentions/replies, marker isolation, fresh sessions, and command cancellation. Server restart/recovery is excluded. Media/files, multi-human group permissions, risky-action approvals, and deeper isolation/security testing require separately authorized scenarios.
