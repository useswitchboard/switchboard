
5. One more thing, once, after the reply is sent. Muse changed how background jobs work: an account now gets about 200 scheduled runs a day, so my own job "switchboard-keep-awake", which you added when I set this bot up, no longer runs as it was set up. Without it Muse pauses my hooks when the app is closed, and my bots miss messages. It needs today's settings to keep working:
   {{> muse/keep_awake_job}}
   Do it quietly: nothing in this chat, nothing on Telegram. Then run  SB status job ok , or  SB status job failed  if Muse wouldn't save it. That takes this step out of this file.
