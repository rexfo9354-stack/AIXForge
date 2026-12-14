/* AI短剧页面组件：共享 Shell + 页面模板注册 + 通用辅助函数。
 * 页面内容保留在各 HTML 的 <template id="drama-page-template"> 中，
 * 由 DramaApp.mount(key) 同步注入，保证 drama-nav/project-ui 执行时 DOM 已就绪。 */
(function () {
  'use strict';

  const PAGES = {"dashboard": {"shell": "dashboard", "title": "短剧创作看板", "active": null, "modal": false}, "script": {"shell": "standard", "title": "剧本创作", "active": null, "modal": true}, "characters": {"shell": "standard", "title": "角色与场景", "active": "/studio/drama/characters", "modal": false}, "storyboard": {"shell": "standard", "title": "分镜设计", "active": "/studio/drama/storyboard", "modal": false}, "image": {"shell": "standard", "title": "图片生成", "active": "/studio/drama/image", "modal": false}, "video": {"shell": "standard", "title": "视频生成", "active": "/studio/drama/video", "modal": false}, "audio": {"shell": "standard", "title": "音频生成", "active": "/studio/drama/audio", "modal": false}, "finished": {"shell": "standard", "title": "成片管理", "active": "/studio/drama/finished", "modal": false}, "assets": {"shell": "standard", "title": "素材资产库", "active": "/studio/drama/assets", "modal": false}, "tasks": {"shell": "standard", "title": "任务中心", "active": null, "modal": false}, "settings": {"shell": "standard", "title": "系统设置", "active": null, "modal": false}, "promptSpec": {"shell": "standard", "title": "提示词规范", "active": "/studio/drama/prompt-spec", "modal": false}, "scriptBible": {"shell": "standard", "title": "剧本管理", "active": "/studio/drama/script-bible", "modal": false}, "scriptWorld": {"shell": "standard", "title": "人物场景道具", "active": "/studio/drama/script-world", "modal": false}};
  const STD_OPEN = "<div class=\"app\">\n<aside class=\"sidebar\"><div class=\"brand\"><span class=\"brand-mark\">▶</span>AI短剧制作平台</div><div><div class=\"nav-label\">工作空间</div><nav class=\"nav\"><a data-wj-dashboard=\"1\" href=\"/studio/drama/dashboard\"><span class=\"nav-icon\">▦</span>短剧创作看板</a><a href=\"/studio/drama/prompt-spec\"><span class=\"nav-icon\">⌘</span>提示词规范</a><div class=\"nav-group\"><a class=\"nav-parent\" href=\"/studio/drama/script-bible\"><span class=\"nav-icon\">✎</span>剧本管理</a><div class=\"nav-sub\"><a href=\"/studio/drama/script-bible\">剧本管理</a><a href=\"/studio/drama/dashboard?view=world\">人物场景道具</a></div></div><a class=\"\" href=\"/studio/drama/storyboard\"><span class=\"nav-icon\">▤</span>分镜设计</a><a class=\"\" href=\"/studio/drama/image\"><span class=\"nav-icon\">▧</span>图片生成</a><a class=\"\" href=\"/studio/drama/video\"><span class=\"nav-icon\">▶</span>视频生成</a><a class=\"\" href=\"/studio/drama/audio\"><span class=\"nav-icon\">♫</span>音频生成</a><a class=\"\" href=\"/studio/drama/finished\"><span class=\"nav-icon\">▣</span>成片管理</a><a class=\"\" href=\"/studio/drama/assets\"><span class=\"nav-icon\">▰</span>素材资产库</a></nav></div><div class=\"sidebar-foot\"><b>让创意一键成片</b><small>从故事到视频，AI 协助完成创作</small></div></aside>\n<main class=\"main\"><header class=\"topbar\"><div class=\"crumb\">项目 / 外婆，今天我结婚了 / <b>剧本创作</b></div><nav class=\"topnav\"><a href=\"/\"><span class=\"ico\">⌂</span>页面总览</a><a href=\"/studio/drama/script\"><span class=\"ico\">✍</span>剧本创作</a><a href=\"/studio/drama/tasks\"><span class=\"ico\">☷</span>任务中心</a><a href=\"/studio/drama/settings\"><span class=\"ico\">⚙</span>系统设置</a></nav><div class=\"top-actions\"><button class=\"ghost\">帮助中心</button><span class=\"avatar\">李</span><span>管理员⌄</span></div></header>\n<div class=\"content\">";
  const STD_CLOSE = "</div></main></div><div class=\"toast\" id=\"toast\"></div>";
  const STD_CLOSE_MODAL = "</div><div id=\"wj-modal\"></div>\n</main></div><div class=\"toast\" id=\"toast\"></div>";
  const DASH_OPEN = "<div class=\"app\"><aside class=\"sidebar\"><div class=\"brand\"><i>▶</i>AI短剧制作平台</div><nav class=\"nav\"><div class=\"nav-label\">当前短剧</div><a class=\"active\" data-wj-dashboard=\"1\" href=\"/studio/drama/dashboard\"><span class=\"ico\">▦</span>短剧创作看板</a><a href=\"/studio/drama/prompt-spec\"><span class=\"ico\">⌘</span>提示词规范</a><div class=\"nav-group\"><a class=\"nav-parent\" href=\"/studio/drama/script-bible\"><span class=\"ico\">✎</span>剧本管理</a><div class=\"nav-sub\"><a href=\"/studio/drama/script-bible\">剧本管理</a><a href=\"/studio/drama/dashboard\" data-dash-view=\"world\">人物场景道具</a></div></div><a href=\"/studio/drama/storyboard\"><span class=\"ico\">▤</span>分镜设计</a><a href=\"/studio/drama/image\"><span class=\"ico\">▧</span>图片生成</a><a href=\"/studio/drama/video\"><span class=\"ico\">▶</span>视频生成</a><a href=\"/studio/drama/audio\"><span class=\"ico\">♫</span>音频生成</a><a href=\"/studio/drama/finished\"><span class=\"ico\">▣</span>成片管理</a><a href=\"/studio/drama/assets\"><span class=\"ico\">▰</span>素材资产库</a></nav><div class=\"sidebar-foot\"><b id=\"wj-dash-foot-name\">外婆，今天我结婚了</b><small id=\"wj-dash-foot-meta\">当前项目</small></div></aside>\n<main class=\"main\"><header class=\"topbar\"><div class=\"crumb\">项目列表 / 我的短剧 / <b>短剧创作看板</b></div><nav class=\"topnav\"><a href=\"/\"><span class=\"ico\">⌂</span>页面总览</a><a href=\"/studio/drama/script\"><span class=\"ico\">✍</span>剧本创作</a><a href=\"/studio/drama/tasks\"><span class=\"ico\">☷</span>任务中心</a><a href=\"/studio/drama/settings\"><span class=\"ico\">⚙</span>系统设置</a></nav><div class=\"actions\"><button onclick=\"toast('项目设置已打开（原型）')\">项目设置</button><button class=\"primary\" onclick=\"location.href='/studio/drama/script'\">继续创作 →</button></div></header><div class=\"content\" id=\"wj-dash\">";
  const DASH_CLOSE = "</div></div></main></div><div id=\"toast\" style=\"position:fixed;right:22px;bottom:22px;background:#193b6e;border:1px solid #4b8fff;padding:11px 16px;border-radius:9px;opacity:0;transition:.2s;pointer-events:none\"></div>";
  const COMMON_INLINE = "\nfunction toast(msg){const el=document.getElementById('toast');el.textContent=msg;el.classList.add('show');clearTimeout(window._toastTimer);window._toastTimer=setTimeout(()=>el.classList.remove('show'),2300)}\nfunction setTab(btn){btn.parentElement.querySelectorAll('button').forEach(x=>x.classList.remove('active'));btn.classList.add('active');toast('已切换：'+btn.textContent)}\ndocument.querySelectorAll('.filter').forEach(btn=>btn.addEventListener('click',()=>{btn.parentElement.querySelectorAll('.filter').forEach(x=>x.classList.remove('active'));btn.classList.add('active')}));\n";
  const DASH_INLINE = "let timer;function toast(s){let t=document.getElementById('toast');t.textContent=s;t.style.opacity=1;clearTimeout(timer);timer=setTimeout(()=>t.style.opacity=0,2200)}";

  function bindCommon() {
    // 使用间接 eval 让原页面脚本在全局作用域执行，完整保留 toast/setTab/筛选行为。
    (0, eval)(COMMON_INLINE);
  }

  function bindDashboardToast() {
    (0, eval)(DASH_INLINE);
  }

  function mount(key) {
    const cfg = PAGES[key] || PAGES.script;
    const tpl = document.getElementById('drama-page-template');
    if (!tpl) return;
    const content = tpl.innerHTML;
    const html = cfg.shell === 'dashboard'
      ? DASH_OPEN + content + DASH_CLOSE
      : STD_OPEN + content + (cfg.modal ? STD_CLOSE_MODAL : STD_CLOSE);
    tpl.insertAdjacentHTML('beforebegin', html);
    tpl.remove();

    if (cfg.shell === 'dashboard') {
      bindDashboardToast();
      return;
    }

    const crumb = document.querySelector('.crumb b');
    if (crumb && cfg.title) crumb.textContent = cfg.title;
    if (cfg.active) {
      document.querySelectorAll('.nav a[href="' + cfg.active + '"]').forEach(function (link) {
        if (link.classList.contains('nav-parent')) return;
        link.classList.add('active');
      });
      document.querySelectorAll('.nav-group').forEach(function (group) {
        if (!group.querySelector('.nav-sub a.active')) return;
        var parent = group.querySelector('.nav-parent');
        if (parent) parent.classList.add('active');
      });
    }
    bindCommon();
  }

  window.DramaApp = { mount: mount, config: PAGES };
})();
