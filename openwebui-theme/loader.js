// Oracle tweaks for Open WebUI. scripts/openwebui.* copy this file to the installed
// open_webui/frontend/static/loader.js before each start; index.html loads /static/loader.js
// (an empty hook in the stock build).
(function () {
  try {
    var root = document.documentElement;
    var t = localStorage.getItem('theme');
    if (!t || t === 'system') {
      localStorage.setItem('theme', 'dark');
      t = 'dark';
    }
    if (t !== 'light') {
      root.classList.remove('light');
      root.classList.add('dark');
    }
    var framed = false;
    try { framed = window.self !== window.top; } catch (e) { framed = true; }
    if (framed) {
      root.classList.add('oracle-embed');
      // first time inside the Oracle page: start with the chat list closed (user can reopen it)
      if (!localStorage.getItem('oracle-embed-init')) {
        localStorage.setItem('oracle-embed-init', '1');
        localStorage.setItem('sidebar', 'false');
      }
    }
  } catch (e) {}
})();
