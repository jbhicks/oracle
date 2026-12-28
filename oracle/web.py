"""Tiny local web UI: http://127.0.0.1:8090 (localhost only). Citations link to kiwix-serve (8085) or the PDF page.

python -m oracle.web [--port 8090]
"""
from __future__ import annotations

import argparse
import html
import json
import mimetypes
import os
import select
import socket
import sys
import threading
import time
import urllib.parse
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import requests

from . import config
from .query import ask, iter_answer
from .store import Store

_CLIENT_GONE = (BrokenPipeError, ConnectionResetError, ConnectionAbortedError)

PAGE = r"""<!doctype html>
<html lang=en data-theme=green>
<meta charset=utf-8>
<meta name=viewport content="width=device-width,initial-scale=1">
<meta name=color-scheme content=dark>
<title>Oracle // Vault Terminal</title>
<script>
try{var _t=localStorage.getItem('oracle-crt-theme');if(_t==='amber'||_t==='green')document.documentElement.setAttribute('data-theme',_t)}catch(e){}
(function(){var m='chat';try{var u=new URLSearchParams(location.search),s=localStorage.getItem('oracle-mode');
m=u.get('mode')||(u.get('q')?'classic':(s||'chat'));}catch(e){}
document.documentElement.classList.add(m==='classic'?'mode-classic':'mode-chat');})();
</script>
<style>
:root{
  --bg:#070b08;
  --bg-wash:#122116;
  --panel:#0c140f;
  --ink:#d8ffe4;
  --muted:#7eaa88;
  --accent:#3dff76;
  --accent-2:#1a8a3e;
  --line:rgba(61,255,118,.28);
  --glow:rgba(61,255,118,.42);
  --warn:#ffc85a;
  --warn-bg:rgba(255,200,90,.08);
  --scan:rgba(0,0,0,.18);
  --grid:rgba(61,255,118,.035);
  --fill:rgba(61,255,118,.08);
  --font:ui-monospace,"Cascadia Mono","Cascadia Code","Consolas","Lucida Console","Menlo","DejaVu Sans Mono",monospace;
}
[data-theme=amber]{
  --bg:#0c0905;
  --bg-wash:#1c150a;
  --panel:#140f08;
  --ink:#ffe9b8;
  --muted:#b89050;
  --accent:#ffb124;
  --accent-2:#a66c00;
  --line:rgba(255,177,36,.3);
  --glow:rgba(255,177,36,.4);
  --warn:#ff7a45;
  --warn-bg:rgba(255,122,69,.1);
  --grid:rgba(255,177,36,.04);
  --fill:rgba(255,177,36,.09);
}
*{box-sizing:border-box}
html,body{margin:0;min-height:100%}
html{color-scheme:dark}
body{
  font:16px/1.55 var(--font);
  color:var(--ink);
  background-color:var(--bg);
  background-image:
    radial-gradient(ellipse 90% 60% at 50% -10%,var(--bg-wash),transparent 60%),
    linear-gradient(var(--grid) 1px,transparent 1px),
    linear-gradient(90deg,var(--grid) 1px,transparent 1px);
  background-size:auto, 28px 28px, 28px 28px;
  letter-spacing:.01em;
  font-variant-numeric:tabular-nums;
}
body::before,body::after{content:"";pointer-events:none;position:fixed;inset:0;z-index:40}
body::before{
  background:repeating-linear-gradient(to bottom,var(--scan) 0 1px,transparent 1px 3px);
  opacity:.4;
}
body::after{background:radial-gradient(ellipse at center,transparent 55%,rgba(0,0,0,.45) 100%)}
::selection{background:var(--accent);color:var(--bg)}
a{color:var(--accent);text-decoration-color:var(--accent-2);text-underline-offset:3px}
a:hover{text-shadow:0 0 8px var(--glow)}
body{display:flex;flex-direction:column} .wrap{position:relative;z-index:1;width:100%;max-width:880px;margin:0 auto;padding:1.6rem 1.15rem 2rem;flex:1;display:flex;flex-direction:column;min-height:100vh}
.mast{position:relative;padding:1rem 1.15rem 1.05rem;margin-bottom:1.15rem;
  background:
    linear-gradient(var(--accent),var(--accent)) 0 0/16px 2px no-repeat,
    linear-gradient(var(--accent),var(--accent)) 0 0/2px 16px no-repeat,
    linear-gradient(var(--accent),var(--accent)) 100% 0/16px 2px no-repeat,
    linear-gradient(var(--accent),var(--accent)) 100% 0/2px 16px no-repeat,
    linear-gradient(var(--accent),var(--accent)) 0 100%/16px 2px no-repeat,
    linear-gradient(var(--accent),var(--accent)) 0 100%/2px 16px no-repeat,
    linear-gradient(var(--accent),var(--accent)) 100% 100%/16px 2px no-repeat,
    linear-gradient(var(--accent),var(--accent)) 100% 100%/2px 16px no-repeat,
    var(--panel);
  border:1px solid var(--line);
  box-shadow:0 0 0 1px rgba(0,0,0,.4),0 0 28px rgba(0,0,0,.25),inset 0 0 40px rgba(0,0,0,.15);
}
.mast-top{display:flex;align-items:center;justify-content:space-between;gap:.75rem;flex-wrap:wrap}
h1{margin:0;font-size:clamp(1.05rem,3.6vw,1.55rem);font-weight:650;letter-spacing:.18em;color:var(--accent);
  text-shadow:0 0 14px var(--glow)}
h1 .sep{opacity:.5;letter-spacing:.08em;padding:0 .1em;text-shadow:none}
.hue{appearance:none;font:inherit;font-size:.68rem;letter-spacing:.16em;cursor:pointer;color:var(--accent);
  background:transparent;border:1px solid var(--line);padding:.35rem .65rem;min-height:32px}
.hue:hover,.hue:focus-visible{border-color:var(--accent);box-shadow:0 0 0 1px var(--accent),0 0 12px var(--glow);outline:none}
.mast-sub{display:flex;align-items:center;gap:.55rem;flex-wrap:wrap;margin-top:.55rem;color:var(--muted);
  font-size:.72rem;letter-spacing:.14em;text-transform:uppercase}
.led{width:8px;height:8px;border-radius:50%;background:var(--accent);box-shadow:0 0 8px var(--accent);flex:none}
@keyframes pulse{50%{opacity:.45}}
@media(prefers-reduced-motion:no-preference){.led{animation:pulse 2.8s ease-in-out infinite}}
.llm-strip{display:flex;align-items:center;gap:.5rem;flex-wrap:wrap;margin-top:.65rem;padding-top:.55rem;
  border-top:1px solid var(--line);font-size:.68rem;letter-spacing:.12em;color:var(--muted);text-transform:uppercase;min-height:1.4em}
.llm-strip .k{color:var(--accent)}
.llm-strip .v{color:var(--ink)}
.llm-strip .dot{width:7px;height:7px;border-radius:50%;background:var(--accent);box-shadow:0 0 8px var(--accent);flex:none}
.llm-strip.busy .dot{background:var(--warn);box-shadow:0 0 10px var(--warn)}
@media(prefers-reduced-motion:no-preference){.llm-strip.busy .dot{animation:pulse 1.1s ease-in-out infinite}}
.llm-strip.off{opacity:.75}
.llm-strip.off .dot{background:var(--muted);box-shadow:none}
.llm-strip .sep{color:var(--line)}
.disclaimer{color:var(--muted);font-size:.88rem;line-height:1.5;margin:0 0 1.2rem;padding:.15rem 0 .15rem .85rem;
  border-left:2px solid var(--accent-2)}
form.ask{margin:1.4rem 0 0}
.prompt{display:block;font-size:.68rem;letter-spacing:.18em;color:var(--accent);margin-bottom:.4rem}
.row{display:flex;align-items:stretch;gap:0;border:1px solid var(--line);background:rgba(0,0,0,.28);
  box-shadow:inset 0 0 0 1px rgba(255,255,255,.02)}
.row:focus-within{border-color:var(--accent);box-shadow:0 0 0 1px var(--accent),0 0 18px var(--glow)}
.gt{display:flex;align-items:center;padding:0 .7rem;color:var(--accent);font-weight:700;user-select:none}
input[name=q]{flex:1;min-width:0;font:inherit;font-size:1.05rem;color:var(--ink);background:transparent;border:0;
  padding:.75rem .2rem;caret-color:var(--accent);outline:none}
input[name=q]::placeholder{color:var(--muted);opacity:.8}
button[type=submit]{font:inherit;font-size:.8rem;font-weight:700;letter-spacing:.16em;color:var(--bg);background:var(--accent);
  border:0;padding:0 1.15rem;cursor:pointer;text-shadow:none}
button[type=submit]:hover,button[type=submit]:focus-visible{filter:brightness(1.08);box-shadow:inset 0 0 0 999px rgba(255,255,255,.08);outline:none}
.raw{display:inline-flex;align-items:center;gap:.5rem;margin-top:.65rem;color:var(--muted);font-size:.86rem;cursor:pointer;user-select:none}
.raw input{appearance:none;width:14px;height:14px;margin:0;border:1px solid var(--accent);background:transparent;cursor:pointer;flex:none}
.raw input:checked{background:var(--accent);box-shadow:inset 0 0 0 2px var(--bg)}
.raw input:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
.idle{color:var(--muted);padding:.3rem 0 0}
.idle .status{font-size:.72rem;letter-spacing:.16em;color:var(--accent);margin:0 0 .55rem}
.hints{margin:0;font-size:.92rem;line-height:1.7}
.hints a{color:var(--ink);text-decoration-color:var(--line)}
.hints a:hover{color:var(--accent)}
.panel{position:relative;margin:1.45rem 0 0;padding:1.25rem 1.15rem 1.1rem;background:var(--panel);border:1px solid var(--line);
  box-shadow:0 0 0 1px rgba(0,0,0,.35),0 0 24px rgba(0,0,0,.2)}
.panel-label{position:absolute;top:0;left:.9rem;transform:translateY(-50%);background:var(--panel);padding:0 .45rem;
  font-size:.68rem;letter-spacing:.18em;color:var(--accent)}
.ans-body{white-space:pre-wrap;overflow-wrap:anywhere;font-size:1.06rem;line-height:1.7;text-shadow:none}
.meta{margin:.7rem 0 0;color:var(--muted);font-size:.75rem;letter-spacing:.08em}
.sources{list-style:none;margin:0;padding:0}
.sources li{display:grid;grid-template-columns:auto 1fr;column-gap:.55rem;padding:.7rem 0;border-top:1px solid var(--line)}
.sources li:first-child{border-top:0;padding-top:.15rem}
.sources .n{color:var(--accent);font-weight:700;grid-row:1 / span 2}
.sources .title{min-width:0}
.sources small{display:block;color:var(--muted);font-size:.8rem;margin-top:.15rem}
.badge{display:inline-block;margin:0 .4rem 0 0;padding:.05rem .4rem 0;border:2px solid var(--accent);
  background:var(--accent);color:var(--bg);font-size:.68rem;font-weight:800;letter-spacing:.14em;line-height:1.4;
  vertical-align:2px;box-shadow:0 0 10px var(--glow)}
.warn{color:var(--warn);background:var(--warn-bg);border-color:var(--warn);padding:1rem 1.1rem}
footer{margin-top:auto;padding-top:1.6rem;border-top:1px solid var(--line);color:var(--muted);
  font-size:.68rem;letter-spacing:.14em}
button[type=submit]:disabled{cursor:wait;filter:saturate(.85)}
.status-log{font-size:.95rem;line-height:1.75}
.status-log .wait{color:var(--muted)}
.status-log .done-line{color:var(--accent)}
.elapsed{margin-top:.55rem;color:var(--muted);font-size:.75rem;letter-spacing:.1em}
.cursor{display:inline-block;width:.6ch;height:1.05em;margin-left:.12rem;background:var(--accent);
  vertical-align:-.15em;box-shadow:0 0 8px var(--glow)}
@media(prefers-reduced-motion:no-preference){.cursor{animation:blink 1.05s step-end infinite}}
@keyframes blink{50%{opacity:0}}
.thread{display:flex;flex-direction:column;gap:1rem;flex:1;margin-top:.4rem}
.msg{position:relative;padding:.85rem 1rem .95rem;border:1px solid var(--line);background:var(--panel);
  box-shadow:0 0 0 1px rgba(0,0,0,.3)}
.msg .who{position:absolute;top:0;right:.7rem;transform:translateY(-50%);background:var(--panel);padding:0 .45rem;
  font-size:.62rem;letter-spacing:.2em;color:var(--muted)}
.msg.user{align-self:flex-end;max-width:94%;background:rgba(0,0,0,.38);border-color:var(--accent-2);
  box-shadow:0 0 0 1px rgba(0,0,0,.3)}
.msg.user .txt{white-space:pre-wrap;overflow-wrap:anywhere}
.msg.ai .status-line{font-size:.72rem;letter-spacing:.14em;color:var(--muted);margin-bottom:.4rem}
.msg.ai .ans-body{white-space:pre-wrap;overflow-wrap:anywhere;font-size:1.05rem;line-height:1.7;
  padding-top:.25rem}
.msg.ai .acursor{display:inline-block;margin-top:.15rem}
.msg.ai .meta{margin:.55rem 0 0}
.msg.ai .panel{margin:.85rem 0 0}
.msg.ai .warn{margin:.85rem 0 0}
.form-extras{display:flex;justify-content:space-between;align-items:center;gap:.6rem;flex-wrap:wrap}
.form-left{display:flex;align-items:center;gap:1.1rem;flex-wrap:wrap}
.form-extras .raw{margin-top:0}
.form-extras .form-actions{display:flex;align-items:center;gap:.45rem}
.model-pick{display:inline-flex;align-items:center;gap:.5rem;color:var(--muted);font-size:.86rem}
.model-pick select{font:inherit;font-size:.86rem;color:var(--ink);background:var(--bg);border:1px solid var(--line);
  padding:.3rem .4rem;min-height:30px;cursor:pointer}
.model-pick select:hover,.model-pick select:focus-visible{border-color:var(--accent);outline:none;
  box-shadow:0 0 0 1px var(--accent)}
#cancel{color:var(--warn);border-color:rgba(255,200,90,.55)}
[data-theme=amber] #cancel{border-color:rgba(255,122,69,.6)}
#cancel:hover,#cancel:focus-visible{border-color:var(--warn);box-shadow:0 0 0 1px var(--warn),0 0 12px var(--warn);outline:none}
.msg.ai .retry{margin:.7rem 0 0;color:var(--warn);border-color:rgba(255,200,90,.55)}
.msg.ai .retry:hover,.msg.ai .retry:focus-visible{border-color:var(--warn);box-shadow:0 0 0 1px var(--warn),0 0 12px var(--warn);outline:none}
.thread>.idle{margin:0}
.thread>.result,.thread>.warn{margin:0}
.tabs{display:flex;align-items:center;gap:.45rem;margin:0 0 1rem;flex-wrap:wrap}
.tab{appearance:none;font:inherit;font-size:.72rem;font-weight:700;letter-spacing:.18em;cursor:pointer;color:var(--muted);
  background:transparent;border:1px solid var(--line);padding:.4rem .95rem;min-height:34px}
.tab:hover{color:var(--accent);border-color:var(--accent)}
.tab[aria-selected=true]{color:var(--bg);background:var(--accent);border-color:var(--accent);box-shadow:0 0 12px var(--glow)}
.tab:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
.tab-note{margin-left:auto;color:var(--muted);font-size:.68rem;letter-spacing:.14em;text-transform:uppercase}
.tab-note .live{color:var(--accent)}
html.mode-chat .wrap{max-width:1560px}
html.mode-chat #classic-pane{display:none}
html.mode-classic #chat-pane{display:none}
#classic-pane{display:flex;flex-direction:column;flex:1}
#chat-pane{display:grid;grid-template-columns:minmax(0,1fr) 380px;gap:1rem;flex:1}
.owui,.side{position:relative;border:1px solid var(--line);background:var(--panel);height:calc(100vh - 300px);min-height:560px;
  box-shadow:0 0 0 1px rgba(0,0,0,.35),0 0 24px rgba(0,0,0,.2)}
.owui iframe{display:block;width:100%;height:100%;border:0;background:var(--panel)}
.owui .down{position:absolute;inset:0;display:flex;flex-direction:column;justify-content:center;gap:.6rem;padding:2rem;
  background:var(--panel);color:var(--warn);font-size:.95rem;line-height:1.6}
.owui .down[hidden]{display:none}
.owui .down code{color:var(--ink)}
.side{display:flex;flex-direction:column;min-width:0}
.side-head{display:flex;justify-content:space-between;align-items:center;gap:.5rem;padding:.65rem .85rem;
  border-bottom:1px solid var(--line);font-size:.68rem;letter-spacing:.18em;color:var(--accent)}
.side-head a{font-size:.64rem;letter-spacing:.14em}
.side-q{padding:.65rem .85rem;border-bottom:1px solid var(--line);font-size:.88rem;line-height:1.5;overflow-wrap:anywhere}
.side-q .st{font-size:.68rem;letter-spacing:.16em;color:var(--muted);margin-bottom:.2rem}
.side-q .st.done{color:var(--accent)}
.side-q .st.err{color:var(--warn)}
.side-list{list-style:none;margin:0;padding:0 .85rem .6rem;overflow:auto;flex:1}
.side-list li{padding:.65rem 0;border-top:1px solid var(--line);overflow-wrap:anywhere}
.side-list li:first-child{border-top:0}
.side-list li.empty{color:var(--muted);font-size:.86rem}
.side-list .n{color:var(--accent);font-weight:700;margin-right:.3rem}
.side-list small{display:block;color:var(--muted);font-size:.76rem;margin-top:.15rem}
.side-list details{margin-top:.35rem}
.side-list summary{cursor:pointer;color:var(--muted);font-size:.68rem;letter-spacing:.16em}
.side-list summary:hover{color:var(--accent)}
.side-list .snip{white-space:pre-wrap;margin:.35rem 0 0;padding:.5rem .6rem;font-size:.82rem;line-height:1.55;
  max-height:15rem;overflow:auto;background:rgba(0,0,0,.3);border-left:2px solid var(--accent-2)}
.side-list .acts{display:flex;gap:.4rem;margin-top:.4rem}
.side-list .acts .hue{min-height:26px;padding:.2rem .55rem;font-size:.62rem}
.viewer{position:fixed;inset:4vh 4vw;z-index:60;display:flex;flex-direction:column;background:var(--panel);
  border:1px solid var(--accent);box-shadow:0 0 0 9999px rgba(0,0,0,.6),0 0 30px var(--glow)}
.viewer[hidden]{display:none}
.viewer-bar{display:flex;align-items:center;gap:.6rem;padding:.5rem .75rem;border-bottom:1px solid var(--line);
  font-size:.72rem;letter-spacing:.12em;color:var(--accent)}
.viewer-bar span{flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.viewer iframe{flex:1;width:100%;border:0;background:#fff}
@media(max-width:1000px){
  #chat-pane{grid-template-columns:1fr}
  .side{height:auto;min-height:0;max-height:70vh}
}
@media(max-width:560px){
  .wrap{padding:1.1rem .85rem 2rem}
  .row{flex-wrap:wrap}
  button[type=submit]{width:100%;padding:.75rem 1rem;border-top:1px solid var(--bg)}
  h1{letter-spacing:.12em}
}
@media(prefers-reduced-motion:reduce){
  .led,.cursor{animation:none}
  a:hover,h1{text-shadow:none}
  .cursor{opacity:1}
}
</style>
<body>
<div class=wrap>
  <header class=mast>
    <div class=mast-top>
      <h1>ORACLE <span class=sep>//</span> VAULT TERMINAL</h1>
      <button type=button class=hue id=theme-btn aria-pressed=false aria-label="Toggle phosphor or amber display">PHOSPHOR</button>
    </div>
    <div class=mast-sub>
      <span class=led aria-hidden=true></span>
      Offline library search with citations
      <span>·</span>
      Localhost only
    </div>
    <div class=llm-strip id=llm-strip aria-label="Live model stats"><span class=dot aria-hidden=true></span><span class=txt>MODEL // connecting&#8230;</span></div>
  </header>
  <p class=disclaimer>The AI can misread sources: check any dose, ratio or measurement in the cited source before acting.</p>
  <nav class=tabs role=tablist aria-label="Display mode">
    <button type=button class=tab role=tab id=tab-chat aria-controls=chat-pane aria-selected=false>CHAT</button>
    <button type=button class=tab role=tab id=tab-classic aria-controls=classic-pane aria-selected=false>CLASSIC</button>
    <span class=tab-note id=tab-note></span>
  </nav>
  <section id=chat-pane aria-label="Chat (Open WebUI, oracle model) with live sources">
    <div class=owui>
      <iframe id=owui title="Open WebUI chat, oracle model" data-src="{owui}" allow="clipboard-write"></iframe>
      <div class=down id=owui-down hidden>
        <strong>OPEN WEBUI IS NOT RUNNING</strong>
        <span>Start it with <code>scripts\openwebui.ps1 -Background</code> (or <code>scripts/openwebui.sh --background</code>). This pane reconnects by itself. CLASSIC mode works without it.</span>
      </div>
    </div>
    <aside class=side aria-label="Oracle sources for the latest chat answer">
      <div class=side-head><span>RAG // SOURCES</span><a id=owui-tab href="#" target=_blank rel=noopener>OPEN WEBUI &#8599;</a></div>
      <div class=side-q id=side-q aria-live=polite><div class=st>STANDING BY</div>Ask in the chat; the passages the Oracle retrieves for each answer appear here.</div>
      <ol class=side-list id=side-list></ol>
    </aside>
  </section>
  <div class=viewer id=viewer hidden role=dialog aria-modal=true aria-labelledby=viewer-title>
    <div class=viewer-bar><span id=viewer-title>SOURCE</span>
      <a id=viewer-open href="#" target=_blank rel=noopener class=hue>NEW TAB</a>
      <button type=button class=hue id=viewer-close>CLOSE</button></div>
    <iframe id=viewer-frame title="Source viewer"></iframe>
  </div>
  <div id=classic-pane>
  <div class=thread id=thread>{body}</div>
  <form class=ask action=/ method=get>
    <label class=prompt for=q>QUERY</label>
    <div class=row>
      <span class=gt aria-hidden=true>&gt;</span>
      <input id=q name=q value="{q}" placeholder="Ask a question, then keep the conversation going" {autofocus} autocomplete=off spellcheck=false>
      <button type=submit>ASK</button>
    </div>
    <div class=form-extras>
      <div class=form-left>
        <label class=raw><input type=checkbox name=raw value=1 {raw}> Sources only (no AI)</label>
        <label class=model-pick>MODEL
          <select id=model name=model title="Choosing a model loads it in Lemonade; one LLM is loaded at a time">{model_options}</select>
        </label>
      </div>
      <div class=form-actions>
        <button type=button class=hue id=cancel hidden>CANCEL</button>
        <button type=button class=hue id=newchat>NEW CHAT</button>
      </div>
    </div>
    <noscript><input type=hidden name=go value=1>
      <p class=disclaimer>JavaScript is off, so there is no live progress display. Submitting can take about a minute.</p>
    </noscript>
  </form>
  </div>
  <footer>BOUND 127.0.0.1 · NO EXTERNAL NETWORK</footer>
</div>
<script>
(function(){
  var KEY='oracle-crt-theme', root=document.documentElement, btn=document.getElementById('theme-btn');
  function apply(t){
    root.setAttribute('data-theme', t);
    try{localStorage.setItem(KEY,t)}catch(e){}
    if(!btn) return;
    btn.textContent=t==='amber'?'AMBER':'PHOSPHOR';
    btn.setAttribute('aria-pressed', t==='amber'?'true':'false');
  }
  var start=root.getAttribute('data-theme')||'green';
  try{
    var qs=new URLSearchParams(location.search).get('theme');
    if(qs==='amber'||qs==='green') start=qs;
  }catch(e){}
  apply(start);
  if(btn) btn.addEventListener('click', function(){ apply(root.getAttribute('data-theme')==='amber'?'green':'amber'); });
})();
(function(){
  var form=document.querySelector('form.ask');
  var thread=document.getElementById('thread');
  var btn=form&&form.querySelector('button[type=submit]');
  var input=document.getElementById('q');
  var rawBox=form&&form.querySelector('input[name=raw]');
  var modelSel=form&&form.querySelector('select[name=model]');
  var newBtn=document.getElementById('newchat');
  var cancelBtn=document.getElementById('cancel');
  var turns=[],cur=null,ctrl=null,t0=0,gen=0,idleTo=null;
  var MAXTURNS=12,MAXCHARS=6000,IDLE_MS=180000;  // bounded context; 180s with no tokens -> timeout
  var INFLIGHT='oracle-inflight';
  function esc(s){return String(s==null?'':s).replace(/[&<>"']/g,function(c){return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c];});}
  function qsUrl(q,raw,model){
    var u='/?q='+encodeURIComponent(q)+(raw?'&raw=1':'');
    if(model)u+='&model='+encodeURIComponent(model);
    try{var th=new URLSearchParams(location.search).get('theme');if(th==='amber'||th==='green')u+='&theme='+th;}catch(e){}
    return u;
  }
  function setBusy(on){
    if(btn){btn.disabled=!!on;btn.textContent=on?'QUERYING…':'ASK';}
    if(cancelBtn)cancelBtn.hidden=!on;
    try{if(on){localStorage.setItem(INFLIGHT,'1');sessionStorage.setItem(INFLIGHT,'1');}
        else{localStorage.removeItem(INFLIGHT);sessionStorage.removeItem(INFLIGHT);}}catch(e){}
  }
  function armIdle(){
    clearTimeout(idleTo);
    idleTo=setTimeout(function(){
      if(!cur||cur.done)return;
      cur.timedOut=true;
      try{if(ctrl)ctrl.abort();}catch(e){}
    },IDLE_MS);
  }
  function elapsed(){return Math.floor((Date.now()-t0)/1000);}
  function startClock(){t0=Date.now();}
  function nearBottom(){return thread.scrollTop+thread.clientHeight>=thread.scrollHeight-90;}
  function scrollDown(force){if(force||nearBottom())thread.scrollTop=thread.scrollHeight;}
  function clearIdle(){var idle=thread.querySelector(':scope>.idle');if(idle)idle.remove();}
  function addUserMsg(text){
    clearIdle();
    var d=document.createElement('div');
    d.className='msg user';
    d.innerHTML='<span class=who>YOU</span><div class=txt>'+esc(text)+'</div>';
    thread.appendChild(d);
    scrollDown(true);
  }
  function addAiShell(){
    clearIdle();
    var d=document.createElement('div');
    d.className='msg ai';
    d.setAttribute('aria-busy','true');
    d.innerHTML='<span class=who>ORACLE</span>'+
      '<div class=status-line><span class=st>&gt; SEARCHING LIBRARY…</span> <span class=cursor aria-hidden=true></span></div>'+
      '<div class=ans-body aria-live=polite hidden></div>'+
      '<span class="acursor cursor" aria-hidden=true hidden></span>'+
      '<p class=meta hidden></p>'+
      '<div class="panel src-panel" hidden><div class=panel-label>SOURCES</div><ol class=sources></ol></div>';
    thread.appendChild(d);
    scrollDown(true);
    return {root:d,st:d.querySelector('.st'),body:d.querySelector('.ans-body'),
            acur:d.querySelector('.acursor'),meta:d.querySelector('.meta'),
            srcPanel:d.querySelector('.src-panel'),srcList:d.querySelector('.sources')};
  }
  function stopCursor(els){
    var line=els.st.parentNode,c=line&&line.querySelector('.cursor');
    if(c)c.remove();
    els.acur.hidden=true;
  }
  function finalize(els,status,model,secs){
    els.root.removeAttribute('aria-busy');
    stopCursor(els);
    els.st.textContent='> '+status;
    if(model){els.meta.hidden=false;els.meta.textContent='MODEL // '+model+(secs!=null?'  ·  '+secs+'s':'');}
  }
  function renderSources(els,sources){
    els.srcList.innerHTML=(sources||[]).map(function(s){
      var loc=s.page?('p.'+s.page):'';
      var badge=s.pinned?'<span class=badge>VERIFIED</span> ':'';
      var prov=s.prov?'<span class=badge>'+esc(String(s.prov).toUpperCase())+'</span> ':'';
      return '<li><span class=n>['+esc(s.n)+']</span><div class=title>'+badge+
        '<a href="'+esc(s.url)+'" target=_blank rel=noopener>'+esc(s.title)+'</a>'+
        '<small>'+prov+esc(s.heading)+' · '+esc(s.source)+' '+esc(loc)+'</small></div></li>';
    }).join('');
    els.srcPanel.hidden=false;
  }
  function trimHistory(){
    while(turns.length>MAXTURNS)turns.shift();
    var total=0,i;
    for(i=0;i<turns.length;i++)total+=turns[i].content.length;
    while(turns.length&&total>MAXCHARS){total-=turns[0].content.length;turns.shift();}
  }
  function settleInterrupted(){  // a turn cut short by a newer message still keeps its partial answer
    if(!cur||cur.done)return;
    if(cur.acc){
      turns.push({role:'assistant',content:cur.acc});
      finalize(cur.els,'ANSWER INTERRUPTED',cur.model,elapsed());
    }else{
      stopCursor(cur.els);
      cur.els.root.removeAttribute('aria-busy');
      cur.els.st.textContent='> INTERRUPTED';
    }
    cur=null;
  }
  function showFail(els,msg,opt){
    var p=document.createElement('p');
    p.className='warn panel';
    p.textContent='ERROR // '+msg;
    if(opt&&opt.retry){
      var b=document.createElement('button');
      b.type='button';
      b.className='hue retry';
      b.textContent='RETRY';
      b.addEventListener('click',function(){
        if(els.root&&els.root.parentNode)els.root.parentNode.removeChild(els.root);
        run(opt.q,opt.raw,{retry:true,model:opt.model});
      });
      p.appendChild(b);
    }
    els.root.appendChild(p);
    finalize(els,'ERROR',null,null);
  }
  function parseSSE(block,handlers){
    var ev='message',data=[];
    block.split('\n').forEach(function(line){
      if(line.indexOf('event:')===0)ev=line.slice(6).trim();
      else if(line.indexOf('data:')===0)data.push(line.slice(5).trim());
    });
    if(!data.length)return;
    var obj;try{obj=JSON.parse(data.join('\n'));}catch(e){return;}
    if(handlers[ev])handlers[ev](obj);
  }
  function run(q,raw,opts){
    if(!thread)return;
    var retry=opts&&opts.retry;
    var model=(opts&&opts.model)||'';
    var my=++gen;
    if(ctrl){try{ctrl.abort();}catch(e){}}
    settleInterrupted();
    trimHistory();
    if(!retry){
      turns.push({role:'user',content:q});
      if(input)input.value='';
      addUserMsg(q);
    }
    var els=addAiShell();
    cur={els:els,acc:'',model:'',done:false};
    setBusy(true);
    startClock();
    try{history.replaceState(null,'',qsUrl(q,raw,model));}catch(e){}
    ctrl=new AbortController();
    armIdle();
    function alive(){return my===gen;}
    function finish(){
      clearTimeout(idleTo);
      setBusy(false);
    }
    var handlers={
      sources:function(d){
        if(!alive())return;
        armIdle();
        renderSources(els,d.sources||[]);
        if(raw){
          els.st.textContent='> SOURCES ONLY — MODEL SKIPPED';
        }else{
          els.st.innerHTML='&gt; CONSULTING MODEL… <span class=cursor aria-hidden=true></span>';
          els.body.hidden=false;
          els.acur.hidden=false;
        }
      },
      model:function(d){
        if(!alive())return;
        armIdle();
        if(d.model)cur.model=d.model;
      },
      token:function(d){
        if(!alive())return;
        armIdle();
        cur.acc+=(d.text||'');
        els.body.hidden=false;
        els.acur.hidden=false;
        els.body.textContent=cur.acc;
        scrollDown(false);
      },
      done:function(d){
        if(!alive())return;
        cur.done=true;
        if(d.model)cur.model=d.model;
        var ans=(d.answer!=null)?d.answer:cur.acc;
        cur.acc=ans;
        if(!raw&&ans){
          els.body.hidden=false;
          els.body.textContent=ans;
          turns.push({role:'assistant',content:ans});
        }
        finalize(els,raw?'SOURCES ONLY — MODEL SKIPPED':'ANSWER READY',cur.model,elapsed());
        finish();
        cur=null;
        scrollDown(false);
      },
      fail:function(d){
        if(!alive())return;
        cur.done=true;
        showFail(els,d.error||'Unknown error');
        finish();
      }
    };
    fetch('/api/stream',{method:'POST',headers:{'Content-Type':'application/json'},signal:ctrl.signal,
      body:JSON.stringify({q:q,raw:!!raw,history:turns.slice(0,turns.length-1),model:model})})
      .then(function(r){
        if(!r.ok)throw new Error('The terminal returned HTTP '+r.status);
        if(!r.body||!r.body.getReader)throw new Error('This browser cannot stream the answer');
        var reader=r.body.getReader(),dec=new TextDecoder(),buf='';
        function pump(){
          return reader.read().then(function(x){
            if(!alive())return;
            if(x.done){if(buf.trim())parseSSE(buf,handlers);return;}
            buf+=dec.decode(x.value,{stream:true});
            var parts=buf.split('\n\n');buf=parts.pop();
            for(var i=0;i<parts.length;i++)parseSSE(parts[i],handlers);
            return pump();
          });
        }
        return pump();
      })
      .then(function(){
        if(!alive())return;
        if(cur&&!cur.done){
          showFail(els,'Lost connection / timed out, try again',{retry:true,q:q,raw:raw,model:model});
          finish();
        }
      })
      .catch(function(err){
        if(!alive())return;
        if(cur&&!cur.done){
          if(cur.cancelled){finish();return;}
          var lost=!!cur.timedOut || (err&&err.name==='AbortError');
          showFail(els,lost?'Lost connection / timed out, try again':
            ((err&&err.message)?err.message:String(err)),
            lost?{retry:true,q:q,raw:raw,model:model}:null);
          finish();
        }
      });
  }
  if(form)form.addEventListener('submit',function(e){
    e.preventDefault();
    var q=(input&&input.value||'').trim();
    if(!q)return;
    run(q,!!(rawBox&&rawBox.checked),{model:modelSel?modelSel.value:''});
  });
  if(cancelBtn)cancelBtn.addEventListener('click',function(){
    if(!cur||cur.done)return;
    cur.cancelled=true;
    gen++;
    if(ctrl){try{ctrl.abort();}catch(e){}}
    clearTimeout(idleTo);
    if(cur.acc){
      turns.push({role:'assistant',content:cur.acc});
      finalize(cur.els,'CANCELLED',cur.model,elapsed());
    }else{
      stopCursor(cur.els);
      cur.els.root.removeAttribute('aria-busy');
      cur.els.st.textContent='> CANCELLED';
    }
    cur.done=true;
    cur=null;
    setBusy(false);
  });
  if(newBtn)newBtn.addEventListener('click',function(){
    gen++;
    if(ctrl){try{ctrl.abort();}catch(e){}}
    clearTimeout(idleTo);
    settleInterrupted();
    setBusy(false);
    turns=[];
    thread.innerHTML='';
    try{
      var th=new URLSearchParams(location.search).get('theme');
      history.replaceState(null,'',(th==='amber'||th==='green')?'/?theme='+th:'/');
    }catch(e){}
    if(input)input.focus();
  });
  document.addEventListener('click',function(e){
    var a=e.target.closest&&e.target.closest('a[href]');
    if(!a)return;
    var u;try{u=new URL(a.getAttribute('href'),location.href);}catch(ex){return;}
    if(u.origin!==location.origin||u.pathname!=='/')return;
    var q=(u.searchParams.get('q')||'').trim();
    if(!q)return;
    e.preventDefault();
    if(rawBox)rawBox.checked=u.searchParams.has('raw');
    var m=u.searchParams.get('model');
    if(m&&modelSel)modelSel.value=m;
    run(q,!!(rawBox&&rawBox.checked),{model:m||(modelSel?modelSel.value:'')});
  });
  try{
    // a previous visit left a pending flag (tab killed mid-query); there is no persisted thread to
    // restore, so just drop the stale marker. A ?q= in the URL still starts a fresh attempt.
    if(localStorage.getItem(INFLIGHT)||sessionStorage.getItem(INFLIGHT)){
      localStorage.removeItem(INFLIGHT);
      sessionStorage.removeItem(INFLIGHT);
    }
  }catch(e){}
  var startQ=(input&&input.value||'').trim();
  var hasResult=thread&&(thread.querySelector('.result')||thread.querySelector('.warn'));
  if(startQ&&!hasResult){
    if(input)input.value='';
    run(startQ,!!(rawBox&&rawBox.checked),{model:modelSel?modelSel.value:''});
  }
})();
</script>
<script>
(function(){
  var root=document.documentElement, MKEY='oracle-mode';
  var tabs={chat:document.getElementById('tab-chat'), classic:document.getElementById('tab-classic')};
  var note=document.getElementById('tab-note');
  var frame=document.getElementById('owui'), down=document.getElementById('owui-down');
  var owuiTab=document.getElementById('owui-tab');
  var list=document.getElementById('side-list'), sideQ=document.getElementById('side-q');
  var viewer=document.getElementById('viewer'), vframe=document.getElementById('viewer-frame');
  var vtitle=document.getElementById('viewer-title'), vopen=document.getElementById('viewer-open');
  var started=false, lastSeq=0;
  owuiTab.href=frame.getAttribute('data-src');
  function esc(s){
    return String(s==null?'':s).replace(/[&<>"']/g,function(c){
      return c==='&'?'&amp;':c==='<'?'&lt;':c==='>'?'&gt;':c==='"'?'&quot;':'&#39;';
    });
  }
  function setNote(txt,live){note.innerHTML=live?'<span class=live>&#9679; '+esc(txt)+'</span>':esc(txt);}
  function setMode(m,save){
    m=m==='classic'?'classic':'chat';
    root.classList.remove('mode-chat','mode-classic');
    root.classList.add('mode-'+m);
    tabs.chat.setAttribute('aria-selected',String(m==='chat'));
    tabs.classic.setAttribute('aria-selected',String(m==='classic'));
    if(save){try{localStorage.setItem(MKEY,m)}catch(e){}}
    if(m==='chat'){startChat();}
    else{setNote('Classic Oracle terminal');var qi=document.getElementById('q');if(qi&&save)qi.focus();}
  }
  tabs.chat.addEventListener('click',function(){setMode('chat',true)});
  tabs.classic.addEventListener('click',function(){setMode('classic',true)});

  function checkOwui(){
    fetch('/api/openwebui',{cache:'no-store'}).then(function(r){return r.json()}).then(function(j){
      if(j&&j.up){
        down.hidden=true;
        if(!frame.getAttribute('src'))frame.setAttribute('src',frame.getAttribute('data-src'));
      }else{
        down.hidden=false;
        setTimeout(checkOwui,5000);
      }
    }).catch(function(){down.hidden=false;setTimeout(checkOwui,5000);});
  }
  function startChat(){
    setNote(lastSeq?'Sources live':'Connecting to sources',!!lastSeq);
    if(started)return;
    started=true;
    checkOwui();
    fetch('/api/last-sources',{cache:'no-store'}).then(function(r){return r.json()}).then(function(j){
      if(j&&j.result)render(j.result);
    }).catch(function(){});
    if(window.EventSource){
      var es=new EventSource('/api/sources-stream');
      es.addEventListener('result',function(e){try{render(JSON.parse(e.data))}catch(_){}});
      es.addEventListener('open',function(){if(root.classList.contains('mode-chat'))setNote('Sources live',true)});
      es.addEventListener('error',function(){if(root.classList.contains('mode-chat'))setNote('Sources reconnecting')});
    }else{
      (function poll(){
        fetch('/api/last-sources',{cache:'no-store'}).then(function(r){return r.json()}).then(function(j){
          if(j&&j.result)render(j.result);
        }).catch(function(){}).then(function(){setTimeout(poll,2000)});
      })();
    }
  }
  var LABEL={searching:'SEARCHING LIBRARY',answering:'ANSWERING',done:'DONE',cancelled:'CANCELLED',error:'ERROR'};
  function render(rec){
    if(!rec||(rec.seq||0)<lastSeq)return;
    lastSeq=rec.seq||0;
    var st=rec.status||'';
    var cls=st==='done'?'st done':(st==='error'||st==='cancelled')?'st err':'st';
    var meta=LABEL[st]||st.toUpperCase();
    if(rec.elapsed!=null)meta+=' \u00b7 '+rec.elapsed+'s';
    if(rec.chat_id)meta+=' \u00b7 CHAT '+String(rec.chat_id).slice(0,8);
    else if(rec.origin==='classic')meta+=' \u00b7 CLASSIC';
    sideQ.innerHTML='<div class="'+cls+'">'+esc(meta)+'</div>&gt; '+esc(rec.question)+
      (rec.error?'<div class=st err>'+esc(rec.error)+'</div>':'');
    var src=rec.sources||[];
    if(!src.length){
      list.innerHTML='<li class=empty>'+(st==='searching'?'Searching the offline library\u2026':'No sources for this answer.')+'</li>';
      return;
    }
    list.innerHTML=src.map(function(s){
      var title=s.title||s.source||'Source';
      var href=s.url||'';
      var head=s.heading&&s.heading!==s.title?s.heading:'';
      var link=href?'<a href="'+esc(href)+'" target=_blank rel=noopener>'+esc(title)+'</a>':esc(title);
      var prov=s.prov?'<span class=badge>'+esc(String(s.prov).toUpperCase())+'</span>':'';
      var bits=[s.source||''];
      if(s.page)bits.push('p. '+s.page);
      if(s.pinned)bits.push('vetted reference');
      else if(typeof s.score==='number')bits.push('RRF score '+s.score.toFixed(4));
      return '<li><div><span class=n>['+esc(s.n)+']</span>'+(s.pinned?'<span class=badge>VERIFIED</span>':'')+prov+link+'</div>'+
        (head?'<small>'+esc(head)+'</small>':'')+
        '<small>'+esc(bits.filter(Boolean).join(' \u00b7 '))+'</small>'+
        (s.snippet?'<details'+(s.n===1?' open':'')+'><summary>SNIPPET</summary><p class=snip>'+esc(s.snippet)+'</p></details>':'')+
        (href?'<div class=acts><button type=button class=hue data-view="'+esc(href)+'" data-title="'+esc(title)+'">VIEW</button>'+
          '<a class=hue href="'+esc(href)+'" target=_blank rel=noopener>NEW TAB</a></div>':'')+
        '</li>';
    }).join('');
  }
  list.addEventListener('click',function(e){
    var b=e.target.closest?e.target.closest('[data-view]'):null;
    if(!b)return;
    vtitle.textContent=b.getAttribute('data-title')||'SOURCE';
    vopen.href=b.getAttribute('data-view');
    vframe.src=b.getAttribute('data-view');
    viewer.hidden=false;
    document.getElementById('viewer-close').focus();
  });
  function closeViewer(){viewer.hidden=true;vframe.removeAttribute('src');}
  document.getElementById('viewer-close').addEventListener('click',closeViewer);
  document.addEventListener('keydown',function(e){if(e.key==='Escape'&&!viewer.hidden)closeViewer();});
  setMode(root.classList.contains('mode-classic')?'classic':'chat',false);
})();
</script>
<script>
(function(){
  var el=document.getElementById('llm-strip');
  if(!el)return;
  var txt=el.querySelector('.txt');
  function add(cls,text){var s=document.createElement('span');s.className=cls;s.textContent=text;txt.appendChild(s);}
  function clear(){while(txt.firstChild)txt.removeChild(txt.firstChild);}
  function render(j){
    var ok=!!(j&&j.ok);
    el.classList.toggle('off',!ok);
    el.classList.toggle('busy',!!(j&&j.busy));
    clear();
    if(!ok){
      add('k','MODEL // ');add('v','OFFLINE');
      el.title='Lemonade is not reachable on 127.0.0.1:13305';
      return;
    }
    if(!j.model){
      add('k','MODEL // ');add('v','NO MODEL LOADED');
      el.title='Lemonade is up but no chat model is loaded';
      return;
    }
    add('k','MODEL // ');add('v',j.model);
    var bits=[];
    if(j.ctx)bits.push('CTX '+Math.round(j.ctx/1024)+'K');
    bits.push(j.busy?'BUSY':'READY');
    if(j.tok_s!=null)bits.push(j.tok_s+' TOK/S');
    if(j.vram_used!=null&&j.vram_total!=null)bits.push('VRAM '+j.vram_used+'/'+j.vram_total+' GB');
    if(j.gpu_pct!=null)bits.push('GPU '+j.gpu_pct+'%');
    if(j.requests!=null)bits.push('REQ '+j.requests);
    for(var i=0;i<bits.length;i++){add('sep','\u2502');add('v',bits[i]);}
    var t=[];
    if(j.ttft!=null)t.push('TTFT '+j.ttft+'s');
    if(j.cpu_pct!=null)t.push('CPU '+j.cpu_pct+'%');
    el.title=t.join(' \u00b7 ');
  }
  function poll(){
    fetch('/api/llm-stats',{cache:'no-store'}).then(function(r){return r.json()}).then(render)
      .catch(function(){render(null)});
  }
  poll();setInterval(poll,1500);
})();
</script>
"""

IDLE = """<div class=idle>
  <p class=status>AWAITING QUERY</p>
  <p class=hints>Try
    <a href="/?q=how%20many%20drops%20of%20bleach%20per%20liter%20of%20water">bleach drops per liter</a>,
    <a href="/?q=how%20to%20make%20oral%20rehydration%20solution">oral rehydration</a>,
    or <a href="/?q=adult%20CPR%20compression%20rate%20and%20depth">adult CPR</a>.
  </p>
</div>"""


_PICKER_MODELS = ["oracle"] + (list(config.LLM_MODELS) if config.LLM_IS_LEMONADE else [])
OPENWEBUI_URL = os.environ.get(
    "ORACLE_OPENWEBUI_URL",
    "http://127.0.0.1:8095/?models=" + ",".join(_PICKER_MODELS),
)


class Results:
    """Last few /v1 retrievals (question, status, sources) for the CHAT side panel; thread-safe."""

    def __init__(self, keep=50):
        self.cond = threading.Condition()
        self.seq = 0
        self.keep = keep
        self.items = []

    def start(self, question, chat_id=None, message_id=None):
        rec = {"id": uuid.uuid4().hex[:12], "chat_id": chat_id, "message_id": message_id, "question": question,
               "status": "searching", "sources": [], "ts": time.time(), "elapsed": None, "error": None}
        with self.cond:
            self.items.append(rec)
            del self.items[:-self.keep]
            self._bump(rec)
        return rec

    def update(self, rec, **kw):
        with self.cond:
            rec.update(kw)
            rec["elapsed"] = round(time.time() - rec["ts"], 1)
            self._bump(rec)

    def _bump(self, rec):
        self.seq += 1
        rec["seq"] = self.seq
        self.cond.notify_all()

    def latest(self, chat_id=None):
        with self.cond:
            for rec in reversed(self.items):
                if not chat_id or rec.get("chat_id") == chat_id:
                    return json.loads(json.dumps(rec))
        return None

    def wait(self, after, timeout):
        """Block until something newer than seq `after` exists; return (seq, newest record or None)."""
        with self.cond:
            self.cond.wait_for(lambda: self.seq > after, timeout)
            seq = self.seq
            newest = max(self.items, key=lambda r: r["seq"]) if self.items else None
            return seq, (json.loads(json.dumps(newest)) if newest and newest["seq"] > after else None)


RESULTS = Results()


def _port_open(url: str) -> bool:
    u = urllib.parse.urlparse(url)
    try:
        with socket.create_connection((u.hostname or "127.0.0.1", u.port or 80), timeout=0.5):
            return True
    except OSError:
        return False


def _llm_stats() -> dict:
    """Best-effort live LLM snapshot from Lemonade for the masthead strip.

    Short timeouts and graceful nulls: the page only ever talks to this proxy, never to
    Lemonade directly, so it keeps working (showing OFFLINE) if Lemonade is down.
    """
    base = config.LLM_BASE_URL.rstrip("/")
    out = {"ok": False, "model": None, "state": "offline", "ctx": None, "busy": False,
           "tok_s": None, "live_tok_s": None, "ttft": None, "vram_used": None,
           "vram_total": None, "gpu_pct": None, "cpu_pct": None, "requests": None}
    if not config.LLM_IS_LEMONADE:
        # Plain OpenAI server: /models answers if it is serving. No load state or tok/s endpoint,
        # so report only what we actually measured (no busy/tok_s guesses).
        try:
            r = requests.get(f"{base}/models", timeout=2, headers=config.llm_headers())
            if r.status_code == 200:
                data = [m for m in r.json().get("data", []) if isinstance(m, dict) and m.get("id")]
                if data:
                    out.update(ok=True, model=data[0]["id"], state="ready",
                               ctx=data[0].get("context_length") or config.LLM_CTX_TOKENS)
        except Exception:
            pass
        return out
    try:
        health = requests.get(f"{base}/health", timeout=2, headers=config.llm_headers()).json()
    except Exception:
        return out
    out["ok"] = True
    llms = [m for m in health.get("all_models_loaded", []) if m.get("type") == "llm"]
    m = (llms or [{}])[0]
    name = m.get("model_name")
    if name:
        out["model"] = name
        ro = m.get("recipe_options") or {}
        out["ctx"] = ro.get("ctx_size") or m.get("max_context_window")
        out["busy"] = bool(m.get("is_busy") or m.get("is_streaming"))
        bhealth = (m.get("backend_health") or "").lower()
        out["state"] = "busy" if out["busy"] else ("loading" if bhealth in ("loading", "starting") else "ready")
    else:
        out["state"] = "empty"
    try:
        st = requests.get(f"{base}/stats", timeout=2, headers=config.llm_headers()).json()
        out["requests"] = st.get("request_count_total")
        out["ttft"] = round(st.get("time_to_first_token") or 0, 2) or None
        rate = st.get("tokens_per_second")
        out["tok_s"] = round(rate, 1) if rate else None
        live = (st.get("live") or {}).get("estimated_tokens_per_second")
        if live and live > 0:
            out["live_tok_s"] = round(live, 1)
            out["tok_s"] = round(live, 1)
    except Exception:
        pass
    try:
        ss = requests.get(f"{base}/system-stats", timeout=2, headers=config.llm_headers()).json()
        gpus = ss.get("gpus") or []
        g = gpus[0] if gpus else {}
        if g.get("memory_used_gb") is not None:
            out["vram_used"] = round(g["memory_used_gb"], 1)
        if g.get("memory_total_gb") is not None:
            out["vram_total"] = round(g["memory_total_gb"], 1)
        gpct = ss.get("gpu_percent")
        out["gpu_pct"] = int(round(gpct)) if gpct is not None else None
        if ss.get("cpu_percent") is not None:
            out["cpu_pct"] = int(round(ss["cpu_percent"]))
    except Exception:
        pass
    return out


def _model_options(selected: str = "") -> str:
    """Options for the CLASSIC model picker: Auto first, then every configured local model."""
    opts = [("", "Auto (loaded model)")] + (list(config.LLM_MODELS.items()) if config.LLM_IS_LEMONADE else [])
    return "".join(
        f'<option value="{html.escape(v)}"{" selected" if v == selected else ""}>{html.escape(t)}</option>'
        for v, t in opts
    )


def page_html(q: str = "", raw: bool = False, body: str | None = None, model: str = "") -> str:
    return (
        PAGE.replace("{q}", html.escape(q), 1)
        .replace("{raw}", "checked" if raw else "", 1)
        .replace("{autofocus}", "autofocus" if not q else "", 1)
        .replace("{body}", IDLE if body is None else body, 1)
        .replace("{owui}", html.escape(OPENWEBUI_URL), 1)
        .replace("{model_options}", _model_options(model), 1)
    )


def public_source(source: dict) -> dict:
    """Copy a source and rewrite file: URLs plus the VERIFIED title for the web UI."""
    out = dict(source)
    out["url"] = file_url(out)
    title = out.get("title") or ""
    pinned = bool(out.get("pinned") or title.upper().startswith("VERIFIED"))
    if pinned and title.upper().startswith("VERIFIED"):
        title = title[8:].lstrip(" :—–-")
        if title:
            title = title[0].upper() + title[1:]
    out["title"] = title
    out["pinned"] = pinned
    return out


def file_url(source: dict) -> str:
    url = source["url"]
    if url.startswith("file:"):
        pu = urllib.parse.urlparse(url)
        fpath = urllib.parse.unquote(pu.path)
        fpath = fpath.lstrip("/") if config.IS_WIN else fpath
        frag = f"#{pu.fragment}" if pu.fragment else (f"#page={source['page']}" if source.get("page") else "")
        return "/file?p=" + urllib.parse.quote(fpath) + frag
    return url


def result_html(res: dict) -> str:
    items = []
    for s in res["sources"]:
        loc = f"p.{s['page']}" if s.get("page") else ""
        title = s["title"]
        pinned = bool(s.get("pinned") or title.upper().startswith("VERIFIED"))
        if pinned and title.upper().startswith("VERIFIED"):
            title = title[8:].lstrip(" :—–-")
            if title:
                title = title[0].upper() + title[1:]
        badge = "<span class=badge>VERIFIED</span> " if pinned else ""
        items.append(
            f"<li><span class=n>[{s['n']}]</span><div class=title>{badge}"
            f"<a href='{html.escape(file_url(s))}' target=_blank rel=noopener>"
            f"{html.escape(title)}</a>"
            f"<small>{html.escape(s['heading'])} · {html.escape(s['source'])} {html.escape(loc)}</small>"
            f"</div></li>"
        )
    ans = html.escape(res["answer"]) if res.get("answer") else "<i>Sources only.</i>"
    model = html.escape(res.get("model") or "-")
    return (
        f"<section class=result>"
        f"<div class=panel><div class=panel-label>ANSWER</div><div class=ans-body>{ans}</div></div>"
        f"<p class=meta>MODEL // {model}</p>"
        f"<div class=panel><div class=panel-label>SOURCES</div>"
        f"<ol class=sources>{''.join(items)}</ol></div>"
        f"</section>"
    )


def _client_closed(handler):
    """True if the browser has already dropped this request's socket.

    Uses select() so we do not flip the socket in and out of blocking mode while the
    request thread may be writing the SSE stream.
    """
    conn = getattr(handler, "connection", None)
    if conn is None:
        return True
    try:
        readable, _, _ = select.select([conn], [], [], 0)
        if not readable:
            return False
        data = conn.recv(1, socket.MSG_PEEK)
        return data == b""
    except OSError:
        return True


def _close_upstream(resps):
    for resp in list(resps):
        try:
            resp.close()
        except Exception:
            pass


MODEL_ID = "oracle"
SRC_MARK = "\n\n---\n**Sources**"
V1_MAX_BODY = 4 * 1024 * 1024


def _msg_text(m):
    """OpenAI message content is a string or a list of {type:text,text} parts."""
    c = m.get("content") if isinstance(m, dict) else None
    if isinstance(c, str):
        return c
    if isinstance(c, list):
        return "\n".join(str(x.get("text") or "") for x in c if isinstance(x, dict) and x.get("type") in (None, "text"))
    return ""


def _openai_split(messages):
    """Last user message is the question; earlier user/assistant turns are the conversation history."""
    turns = []
    for m in messages:
        if not isinstance(m, dict) or m.get("role") not in ("user", "assistant"):
            continue
        text = _msg_text(m)
        if m["role"] == "assistant" and SRC_MARK in text:  # drop the Sources block we appended earlier
            text = text.split(SRC_MARK, 1)[0]
        text = text.strip()
        if text:
            turns.append({"role": m["role"], "content": text})
    while turns and turns[-1]["role"] != "user":
        turns.pop()
    if not turns:
        return "", []
    return turns[-1]["content"], turns[:-1]


def _sources_markdown(sources, base):
    lines = []
    for s in sources or []:
        url = s.get("url") or ""
        if url.startswith("/"):
            url = base + url
        title = (s.get("title") or "source").replace("[", "(").replace("]", ")")
        head = (s.get("heading") or "").replace("[", "(").replace("]", ")")
        hl, tl = head.lower(), title.lower()
        label = f"{title} - {head}" if head and hl not in tl and tl not in hl else (head if head and tl in hl else title)
        loc = f" (p.{s['page']})" if s.get("page") else ""
        tag = " **[VERIFIED]**" if s.get("pinned") else ""
        link = f"[{label}]({url.replace(' ', '%20').replace(')', '%29')})" if url else label
        lines.append(f"{s.get('n')}. {link}{loc}{tag}")
    return (SRC_MARK + "\n\n" + "\n".join(lines) + "\n") if lines else ""


class H(BaseHTTPRequestHandler):
    st = None

    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype="text/html; charset=utf-8"):
        b = body.encode() if isinstance(body, str) else body
        try:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)
        except _CLIENT_GONE:
            return

    def _stream(self, q, raw, history=None, model=None):
        try:
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache, no-transform")
            self.send_header("Connection", "close")  # keep-alive here would hold the socket open after the last event
            self.send_header("X-Accel-Buffering", "no")
            self.end_headers()
        except _CLIENT_GONE:
            return
        stop, upstream, on_upstream = self._guard()
        try:
            events = iter_answer(q, use_llm=not raw, st=self.st, history=history,
                                 should_stop=stop.is_set, on_upstream=on_upstream,
                                 model=model or None)
            base = f"http://127.0.0.1:{self.server.server_address[1]}"
            for ev in self._tracked(q, events, base, "classic"):
                if stop.is_set():
                    break
                if ev.get("event") == "sources":
                    ev = dict(ev)
                    ev["sources"] = [public_source(s) for s in ev.get("sources") or []]
                typ = ev.get("event") or "message"
                if typ == "error":
                    typ = "fail"
                    ev = {"event": "fail", "error": ev.get("error") or "Unknown error"}
                line = f"event: {typ}\ndata: {json.dumps(ev, ensure_ascii=False)}\n\n"
                try:
                    self.wfile.write(line.encode())
                    self.wfile.flush()
                except _CLIENT_GONE:
                    stop.set()
                    _close_upstream(upstream)
                    return
        except _CLIENT_GONE:
            stop.set()
            _close_upstream(upstream)
            return
        except Exception as e:
            if stop.is_set():
                return
            try:
                payload = json.dumps({"event": "fail", "error": str(e)}, ensure_ascii=False)
                self.wfile.write(f"event: fail\ndata: {payload}\n\n".encode())
                self.wfile.flush()
            except _CLIENT_GONE:
                return
        finally:
            stop.set()
            _close_upstream(upstream)

    def _guard(self):
        """Stop flag + upstream list; a watcher thread closes Lemonade's stream if the browser disconnects."""
        stop = threading.Event()
        upstream = []

        def on_upstream(resp):
            upstream.append(resp)
            if stop.is_set():
                _close_upstream(upstream)

        def watch():
            while not stop.wait(0.25):
                if _client_closed(self):
                    stop.set()
                    _close_upstream(upstream)
                    return

        threading.Thread(target=watch, name="oracle-sse-watch", daemon=True).start()
        return stop, upstream, on_upstream

    def _sources_stream(self):
        """SSE feed of the newest retrieval record (event: result); comments every 15 s keep it alive."""
        try:
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache, no-transform")
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(b"retry: 3000\n\n")
            self.wfile.flush()
            seq, end = RESULTS.seq, time.time() + 1800  # EventSource reconnects after the half-hour cap
            while time.time() < end:
                seq, rec = RESULTS.wait(seq, 15)
                if rec:
                    data = json.dumps(rec, ensure_ascii=False)
                    self.wfile.write(f"id: {rec['seq']}\nevent: result\ndata: {data}\n\n".encode())
                else:
                    self.wfile.write(b": ping\n\n")
                self.wfile.flush()
        except _CLIENT_GONE + (OSError,):
            return

    def _json(self, code, obj):
        self._send(code, json.dumps(obj, ensure_ascii=False), "application/json; charset=utf-8")

    def _v1_parts(self, q, history, stop, on_upstream, base, track=None, model=None):
        """Yield answer text pieces for the OpenAI endpoints: tokens, then a Markdown Sources block.

        Each call is recorded in RESULTS (keyed by Open WebUI's X-OpenWebUI-Chat-Id header when it is
        forwarded) so the CHAT side panel can show the retrieved passages live. `track` is False for Open WebUI
        background task calls (title/tags/follow-ups), which must not replace the user's last result."""
        streamed, sources, answer = False, [], None
        events = iter_answer(q, use_llm=True, st=self.st, history=history,
                             should_stop=stop.is_set, on_upstream=on_upstream,
                             model=model or None)
        if track is not False:
            events = self._tracked(q, events, base, "chat", self.headers.get("X-OpenWebUI-Chat-Id") or None,
                                   self.headers.get("X-OpenWebUI-Message-Id") or None)
        for ev in events:
            if stop.is_set():
                return
            typ = ev.get("event")
            if typ == "sources":
                sources = [public_source(s) for s in ev.get("sources") or []]
            elif typ == "token":
                streamed = True
                yield ev.get("text") or ""
            elif typ == "done":
                answer = ev.get("answer")
            elif typ == "error":
                yield f"\n\n**Error:** {ev.get('error') or 'Unknown error'}"
                return
        if stop.is_set():
            return
        if not streamed and answer:
            yield answer
        yield _sources_markdown(sources, base)

    def _tracked(self, q, events, base, origin, chat_id=None, message_id=None):
        """Pass iter_answer events through while mirroring them into RESULTS (every real query, any path)."""
        rec = RESULTS.start(q, chat_id, message_id)
        rec["origin"] = origin
        status, err = "cancelled", None
        try:
            for ev in events:
                typ = ev.get("event")
                if typ == "sources":
                    srcs = [public_source(s) for s in ev.get("sources") or []]
                    for s in srcs:
                        if (s.get("url") or "").startswith("/"):
                            s["url"] = base + s["url"]
                    RESULTS.update(rec, status="answering", sources=srcs)
                elif typ == "done":
                    status = "done"
                elif typ == "error":
                    status, err = "error", ev.get("error") or "Unknown error"
                yield ev
        except Exception as e:
            status, err = "error", str(e)
            raise
        finally:
            RESULTS.update(rec, status=status, error=err)

    def _v1_chat(self, payload):
        msgs = payload.get("messages")
        q, history = _openai_split(msgs) if isinstance(msgs, list) else ("", [])
        if not q:
            return self._json(400, {"error": {"message": "messages must end with a user message", "type": "invalid_request_error"}})
        req_model = str(payload.get("model") or MODEL_ID)
        if req_model == MODEL_ID:
            model = None          # auto: use whatever Lemonade has loaded
        elif req_model in config.LLM_MODELS:
            model = req_model     # explicit local model: load it if needed
        else:
            choices = ", ".join([MODEL_ID] + list(config.LLM_MODELS))
            return self._json(404, {"error": {"message": f"unknown model {req_model!r}; use one of: {choices}",
                                              "type": "invalid_request_error"}})
        base = f"http://127.0.0.1:{self.server.server_address[1]}"
        cid, created = "chatcmpl-" + uuid.uuid4().hex[:24], int(time.time())
        # Open WebUI background tasks (titles, tags, follow-ups, search queries) arrive as "### Task:" prompts
        track = False if any("### Task:" in _msg_text(m) for m in (msgs if isinstance(msgs, list) else []) if isinstance(m, dict)) else None

        def chunk(delta, finish=None):
            return {"id": cid, "object": "chat.completion.chunk", "created": created, "model": req_model,
                    "choices": [{"index": 0, "delta": delta, "finish_reason": finish}]}

        if not payload.get("stream"):
            stop, upstream, on_up = self._guard()
            try:
                text = "".join(self._v1_parts(q, history, stop, on_up, base, track, model=model))
            finally:
                stop.set()
                _close_upstream(upstream)
            if stop.is_set() and not text:
                return
            return self._json(200, {
                "id": cid, "object": "chat.completion", "created": created, "model": req_model,
                "choices": [{"index": 0, "message": {"role": "assistant", "content": text}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
            })
        try:
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache, no-transform")
            self.send_header("Connection", "close")
            self.send_header("X-Accel-Buffering", "no")
            self.end_headers()
        except _CLIENT_GONE:
            return
        stop, upstream, on_up = self._guard()

        def emit(obj):
            self.wfile.write(("data: " + (obj if isinstance(obj, str) else json.dumps(obj, ensure_ascii=False)) + "\n\n").encode())
            self.wfile.flush()

        try:
            emit(chunk({"role": "assistant", "content": ""}))
            for piece in self._v1_parts(q, history, stop, on_up, base, track, model=model):
                if piece:
                    emit(chunk({"content": piece}))
            if not stop.is_set():
                emit(chunk({}, "stop"))
                emit("[DONE]")
        except _CLIENT_GONE:
            stop.set()
        except Exception as e:
            if not stop.is_set():
                try:
                    emit(chunk({"content": f"\n\n**Error:** {e}"}))
                    emit(chunk({}, "stop"))
                    emit("[DONE]")
                except _CLIENT_GONE:
                    pass
        finally:
            stop.set()
            _close_upstream(upstream)

    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        qs = urllib.parse.parse_qs(u.query)
        if u.path == "/file":  # serve a PDF from the corpus only
            p = Path(qs.get("p", [""])[0]).resolve()
            if (config.CORPUS.resolve() in p.parents or config.REFERENCE.resolve() in p.parents) and p.is_file():
                ctype = (
                    "text/plain; charset=utf-8"
                    if p.suffix == ".md"
                    else (mimetypes.guess_type(p.name)[0] or "application/octet-stream")
                )
                return self._send(200, p.read_bytes(), ctype)
            return self._send(404, "not found")
        if u.path in ("/v1/models", "/v1/models/"):
            data = [{"id": MODEL_ID, "object": "model", "created": 0, "owned_by": "oracle"}]
            if config.LLM_IS_LEMONADE:
                data += [{"id": name, "object": "model", "created": 0, "owned_by": "oracle"}
                         for name in config.LLM_MODELS]
            return self._json(200, {"object": "list", "data": data})
        if u.path == "/api/last-sources":
            return self._json(200, {"seq": RESULTS.seq, "result": RESULTS.latest(qs.get("chat_id", [""])[0] or None)})
        if u.path == "/api/sources-stream":
            return self._sources_stream()
        if u.path == "/api/openwebui":
            return self._json(200, {"url": OPENWEBUI_URL, "up": _port_open(OPENWEBUI_URL)})
        if u.path == "/api/llm-stats":
            return self._json(200, _llm_stats())
        if u.path == "/api/stream":
            return self._stream(qs.get("q", [""])[0].strip(), "raw" in qs,
                                model=qs.get("model", [""])[0].strip() or None)
        if u.path == "/api/ask":
            res = ask(qs.get("q", [""])[0], use_llm="raw" not in qs, st=self.st,
                      model=qs.get("model", [""])[0].strip() or None)
            return self._send(200, json.dumps(res, indent=2), "application/json")
        q = qs.get("q", [""])[0].strip()
        model = qs.get("model", [""])[0].strip()
        body = None
        if q and "go" in qs:  # no-JS fallback: one blocking render, same as before
            try:
                body = result_html(ask(q, use_llm="raw" not in qs, st=self.st, model=model or None))
            except Exception as e:
                body = f"<p class='warn panel'>ERROR // {html.escape(str(e))}</p>"
        elif q:
            body = ""  # JS starts the live query; do not block this request on the model
        self._send(200, page_html(q, "raw" in qs, body, model))

    def do_POST(self):
        # chat follow-ups arrive as JSON {q, raw, history}; GET /api/stream stays for one-shot queries
        u = urllib.parse.urlparse(self.path)
        if u.path in ("/v1/chat/completions", "/v1/chat/completions/"):
            try:
                n = int(self.headers.get("Content-Length") or 0)
                if n <= 0 or n > V1_MAX_BODY:
                    raise ValueError("bad length")
                body = json.loads(self.rfile.read(n).decode("utf-8"))
                if not isinstance(body, dict):
                    raise ValueError("bad body")
            except Exception:
                return self._json(400, {"error": {"message": "bad request", "type": "invalid_request_error"}})
            return self._v1_chat(body)
        if u.path != "/api/stream":
            return self._send(405, "method not allowed", "text/plain; charset=utf-8")
        try:
            n = int(self.headers.get("Content-Length") or 0)
            if n <= 0 or n > 65536:
                raise ValueError("bad length")
            payload = json.loads(self.rfile.read(n).decode("utf-8"))
            if not isinstance(payload, dict):
                raise ValueError("bad body")
        except Exception:
            return self._send(400, "bad request", "text/plain; charset=utf-8")
        q = str(payload.get("q") or "").strip()
        raw = bool(payload.get("raw"))
        model = str(payload.get("model") or "").strip()
        history = payload.get("history")
        if not isinstance(history, list):
            history = None
        self._stream(q, raw, history=history, model=model or None)


class Server(ThreadingHTTPServer):
    def handle_error(self, request, client_address):
        typ = sys.exc_info()[0]
        if typ and issubclass(typ, _CLIENT_GONE):
            return
        super().handle_error(request, client_address)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=config.WEB_PORT)
    a = ap.parse_args()
    H.st = Store(readonly=True)
    srv = Server(("127.0.0.1", a.port), H)
    print(f"Oracle web UI on http://127.0.0.1:{a.port} (localhost only)")
    srv.serve_forever()


if __name__ == "__main__":
    main()
