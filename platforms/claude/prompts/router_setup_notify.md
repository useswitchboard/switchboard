{{> claude/router_setup}}

Also: in step 3, pass notify_session_id "{{SETUP_SESSION_ID}}" to router_setup as well, so the router tells that session OWNER CLAIMED when the owner claims the bot. When it's running, or if setup stops, send_message session_id "{{SETUP_SESSION_ID}}" one line: ROUTER RUNNING, ROUTER NEEDS TOKEN, or ROUTER FAILED: <reason>.
