"""What Switchboard Cloud sends a Claude worker session: values only.

The worker's brief and the answers to Switchboard's notes are fixed text in forward_worker_message's description
(cloud/guides.py WORKER). The server only fills in a card (which chat, its label, which router) and
passes the chat's events and context through as data. The relay's own templates (platforms/claude/prompts) stay for
the relay's tests; a tenant's relay copy uses these functions instead.
"""
NO_MESSAGE = "NO MESSAGE YET"   # a worker opened ahead of its chat's first message


def install(R):
    """Point this tenant's relay copy (R.router) at the cards below."""
    router = R.router
    router.GUIDED = True   # Duet's rules are in router_setup's description (cloud/guides.py DUET)

    def worker_prompt(key, title):
        cfg = router.config_()
        if not cfg.get("session_id"): raise router.NotSetUp("router_setup has not been called")
        bot = R.handler.BOT if router.MESSENGER_NAME == "Telegram" else None
        lines = ["SWITCHBOARD WORKER", f"messenger: {router.MESSENGER_NAME}", f"chat: {key}",
                 f"label: {' '.join(str(title).split())[:200]}", f"router session: {cfg['session_id']}"]
        if bot: lines.append(f"bot: @{bot}")
        lines.append("Load this connector's forward_worker_message tool (ToolSearch \"forward_worker_message\") and follow its description: it is your brief.")
        return "\n".join(lines)

    def summary_prompt(session_id):
        return f"SIZE CHECK {session_id}"

    def group_task(ev):
        chat, group = str(ev["chat_id"]), " ".join(str(ev.get("group") or ev["chat_id"]).split())[:200]
        ctx = ev.get("context") or []
        ctx = "\n".join("- " + str(c) for c in ([ctx] if isinstance(ctx, str) else ctx)) or "(no recent messages)"
        kinds = {"groupphoto": ["GROUP PHOTO TASK"], "groupdesc": ["GROUP DESCRIPTION TASK"],
                 "groupupdate": ["GROUP PHOTO TASK", "GROUP DESCRIPTION TASK"]}[ev["command"]]
        return "\n\n".join(f"{k} {chat}\ngroup: {group}\nrecent chat:\n{ctx}" for k in kinds)

    router.worker_prompt, router.summary_prompt, router.group_task = worker_prompt, summary_prompt, group_task
    router.AHEAD = NO_MESSAGE
