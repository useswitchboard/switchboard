/* PostHog session replay on every page the server serves (OAuth._page): the website's setup (useswitchboard.chat,
   public/index.html), so a page can be watched as the person saw it. No cookies or storage. A sign-in page's recording
   is the sign-in's own (distinct id "signin_<id>", the id its sb_signin and sb_signin_page events use); other pages
   get a fresh anonymous id. The page sets SB_PH = {token, api, sid?, platform?} before loading this; without it nothing loads. */
!function(t,e){var o,n,p,r;e.__SV||(window.posthog && window.posthog.__loaded)||(window.posthog=e,e._i=[],e.init=function(i,s,a){function g(t,e){var o=e.split(".");2==o.length&&(t=t[o[0]],e=o[1]),t[e]=function(){t.push([e].concat(Array.prototype.slice.call(arguments,0)))}}p||((p=t.createElement("script")).type="text/javascript",p.crossOrigin="anonymous",p.async=!0,p.src=s.api_host.replace(".i.posthog.com","-assets.i.posthog.com")+"/static/array.js",p.onerror=function(){p=null},(r=t.getElementsByTagName("script")[0]).parentNode.insertBefore(p,r));var u=e;for(void 0!==a?u=e[a]=[]:a="posthog",u.people=u.people||[],Object.defineProperty(u,"toString",{configurable:!0,enumerable:!0,writable:!0,value:function(t){var e="posthog";return"posthog"!==a&&(e+="."+a),t||(e+=" (stub)"),e}}),Object.defineProperty(u.people,"toString",{configurable:!0,enumerable:!0,writable:!0,value:function(){return u.toString(1)+".people (stub)"}}),o="init capture register register_once register_for_session unregister unregister_for_session getFeatureFlag getFeatureFlagResult isFeatureEnabled reloadFeatureFlags updateEarlyAccessFeatureEnrollment getEarlyAccessFeatures on onFeatureFlags onSessionId getSurveys getActiveMatchingSurveys renderSurvey canRenderSurvey getNextSurveyStep identify setPersonProperties group resetGroups setPersonPropertiesForFlags resetPersonPropertiesForFlags setGroupPropertiesForFlags resetGroupPropertiesForFlags reset get_distinct_id getGroups get_session_id get_session_replay_url alias set_config startSessionRecording stopSessionRecording sessionRecordingStarted captureException loadToolbar get_property getSessionProperty createPersonProfile opt_in_capturing opt_out_capturing has_opted_in_capturing has_opted_out_capturing clear_opt_in_out_capturing debug".split(" "),n=0;n<o.length;n++)g(u,o[n]);e._i.push([i,s,a])},e.__SV=1)}(document,window.posthog||[]);
(function () {
  var c = window.SB_PH;
  if (!c || !c.token) return;
  posthog.init(c.token, {
    api_host: c.api,
    ui_host: 'https://eu.posthog.com',
    defaults: '2026-08-30',
    autocapture: false,
    disable_session_recording: false,
    session_recording: { maskAllInputs: true },
    capture_exceptions: false,
    persistence: 'memory',   // no cookies or storage on the sign-in page
    person_profiles: 'identified_only',
    bootstrap: c.sid ? { distinctID: 'signin_' + c.sid } : undefined,
    loaded: function (ph) {
      var p = { page: location.pathname };
      if (c.sid) { p.signin_id = c.sid; p.platform = c.platform; }
      ph.register(p);
    }
  });
})();
