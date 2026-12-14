
function wjRenderDashboard() {
  var P = window.WJ.project;
  var esc = function (s) { return String(s == null ? "" : s).replace(/[&<>"]/g, function (c) {
    return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]; }); };
  function pill(st) {
    var c = /失败/.test(st) ? "red" : /已确认|已完成|成功|已归档/.test(st) ? "green"
      : /生成中|进行中|待审核|制作中/.test(st) ? "yellow"
      : /排队|待开始|待生成|待提交/.test(st) ? "blue" : "";
    return '<span class="pill ' + c + '">' + esc(st) + '</span>';
  }
  function bar(w) { return '<div class="progress"><i style="width:' + w + '%"></i></div>'; }
  function pct(a, b) { return b ? Math.round(a / b * 100) : 0; }

  var segs = P.segments || [], shots = P.shots || [], tasks = P.tasks || [],
      audio = P.audio || [], films = P.films || [], chars = P.characters || [],
      scenes = P.scenes || [], props = P.props || [];
  function cnt(list, re, key) {
    return list.filter(function (x) { return re.test(x[key] || ""); }).length;
  }
  var shotOK = cnt(shots, /已确认/, "status");
  var tDone = cnt(tasks, /成功|已确认/, "status");
  var tFail = cnt(tasks, /失败/, "status");
  var tRun = cnt(tasks, /生成中|排队/, "status");
  var pend = tasks.length - tDone;
  var audioDone = cnt(audio, /已确认/, "status");
  var filmOK = cnt(films, /已归档|已通过/, "review");
  var frames = shots.filter(function (x) { return x.first && x.last; }).length;
  var assets = chars.length + scenes.length + props.length;
  var framePct = pct(frames, shots.length);
  var videoPct = pct(shotOK, shots.length);
  var audioPct = pct(audioDone, audio.length);
  var filmPct = pct(filmOK, films.length);
  var overall = Math.round((100 + 100 + framePct + videoPct + audioPct + filmPct) / 6);
  var stage = "制作收尾";
  (P.stages || []).forEach(function (st) { if (st[1] === "进行中" && stage === "制作收尾") stage = st[0]; });

  var html = "";

  /* 标题区 */
  html += '<div class="head"><div><div class="eyebrow">DRAMA WORKSPACE / PROJECT OVERVIEW</div>' +
    '<h1>《' + esc(P.name) + '》 ' + pill(P.status) + '</h1><p>' + esc(P.intro) + '</p></div>' +
    '<div class="actions"><button onclick="toast(\'已复制项目链接（演示）\')">分享项目</button>' +
    '<button class="primary" onclick="toast(\'已创建新版本（演示）\')">＋ 新建版本</button></div></div>';

  /* Hero */
  html += '<section class="hero"><div><span class="pill">' + esc(P.genre) + '</span>' +
    '<h2>把一个温暖的故事，制作成完整短剧</h2>' +
    '<p>围绕外婆、婚礼与家庭记忆展开，以手机视频通话为情感线索，完成从剧本到成片的完整制作。</p>' +
    '<div class="hero-meta"><span>项目编号：' + esc(P.code) + '</span><span>画幅：' + esc(P.ratio) +
    '</span><span>单集时长：' + esc(P.duration) + '</span><span>片段：' + segs.length + ' × 8 秒</span></div></div>' +
    '<div class="hero-art">🎬</div></section>';

  /* 统计卡 */
  html += '<div class="stats">' +
    '<div class="stat"><small>整体制作进度</small><b>' + overall + '%</b>' + bar(overall) +
    '<span>当前阶段：' + esc(stage) + '</span></div>' +
    '<div class="stat"><small>剧本与分镜</small><b>' + segs.length + ' <small style="display:inline">/ ' + segs.length + ' 片段</small></b>' +
    '<span>' + shots.length + ' 个镜头 · 剧本已完成并确认</span></div>' +
    '<div class="stat"><small>素材资产</small><b>' + assets + '</b><span>角色、场景与道具</span></div>' +
    '<div class="stat"><small>待处理任务</small><b>' + pend + '</b><span>' + tRun + ' 个运行/排队 · ' + tFail + ' 个待重试</span></div></div>';

  /* 创作流程 */
  html += '<div class="section-head"><div><h3>创作流程</h3><p>按顺序完成每个环节，系统会自动汇总当前项目的制作进度</p></div><span class="pill blue">项目工作流</span></div>';
  function step(href, icon, badge, cls, title, desc, prog, footL, footR) {
    return '<a class="step" href="' + href + '"><div class="step-top"><span class="step-icon">' + icon +
      '</span><span class="pill ' + cls + '">' + badge + '</span></div><h4>' + title + '</h4><p>' + desc + '</p>' +
      (prog == null ? "" : bar(prog)) + '<div class="step-foot"><span>' + footL + '</span><b>' + footR + '</b></div></a>';
  }
  html += '<div class="workflow">' +
    step('/studio/drama/script', '✍', '已完成', 'green', '01 · 剧本创作', '故事大纲、片段剧情与镜头脚本', 100,
      segs.length + ' 片段 · ' + shots.length + ' 镜头', '100%') +
    step('/studio/drama/characters', '♙', '已完成', 'green', '02 · 角色与场景', '角色设定、人物形象、场景与道具设定', 100,
      chars.length + ' 角色 · ' + scenes.length + ' 场景 · ' + props.length + ' 道具', '100%') +
    step('/studio/drama/image', '▧', framePct >= 100 ? '已完成' : '进行中', framePct >= 100 ? 'green' : 'yellow',
      '03 · 图片生成', '角色定妆、场景图与镜头首尾关键帧', framePct,
      '首尾关键帧 ' + frames + '/' + (shots.length * 2), framePct + '%') +
    step('/studio/drama/video', '▶', videoPct ? '进行中' : '待开始', videoPct ? 'yellow' : 'blue',
      '04 · 视频生成', '镜头片段生成、镜头衔接与画面检查', videoPct,
      '镜头已确认 ' + shotOK + '/' + shots.length, videoPct + '%') +
    step('/studio/drama/audio', '♫', audioPct ? '进行中' : '待开始', audioPct ? 'yellow' : 'blue',
      '05 · 音频生成', '角色配音、旁白、背景音乐与音效', audioPct,
      '音频已确认 ' + audioDone + '/' + audio.length, audioPct + '%') +
    step('/studio/drama/finished', '▣', filmPct ? '进行中' : '待开始', filmPct ? 'yellow' : 'blue',
      '06 · 成片管理', '片段合成、字幕校对、审核与成片导出', filmPct,
      '成片 ' + filmOK + '/' + films.length + ' 已归档', filmPct + '%') +
    step('/studio/drama/assets', '▰', '持续积累', '', '素材资产库', '统一管理本剧角色、场景、图片、视频和音频', null,
      assets + ' 项资产', '打开资产库 →') +
    step('/studio/drama/tasks', '▤', pend ? '有任务运行' : '暂无任务', pend ? 'yellow' : '',
      '任务中心', '查看生成队列、运行状态、失败任务与日志', null,
      pend + ' 项待处理', '查看任务 →') +
    '</div>';

  /* 片段制作进度 */
  html += '<div class="section-head"><div><h3>片段制作进度</h3><p>以片段为单位跟踪制作情况，快速定位尚未完成的内容</p></div>' +
    '<button onclick="toast(\'已进入分镜设计（演示）\')">查看全部分镜 →</button></div>';
  var W = { "已确认": 100, "待审核": 80, "生成中": 50, "排队中": 30, "待提交": 10 };
  html += '<div class="lower"><section class="panel">';
  segs.forEach(function (sg, i) {
    var ss = shots.filter(function (x) { return x.seg === sg.id; });
    var p = ss.length ? Math.round(ss.reduce(function (a, x) {
      return a + (W[x.status] != null ? W[x.status] : 20); }, 0) / ss.length) : 0;
    html += '<div class="episode"><div class="ep-no">' + (i < 9 ? '0' : '') + (i + 1) + '</div><div><b>' + esc(sg.name) +
      '</b><small>' + esc(sg.scene) + ' · ' + esc(sg.chars) + '</small>' + bar(p) + '</div>' +
      '<div class="status">' + pill(sg.status) + '<small>' + p + '%</small></div></div>';
  });
  html += '</section><div style="display:grid;gap:14px;align-content:start">';

  /* 最近任务 */
  html += '<section class="panel"><div class="section-head" style="margin:0 0 8px"><h3>最近任务</h3>' +
    '<a style="color:#8db8ff;text-decoration:none;font-size:10px" href="/studio/drama/tasks">全部任务 →</a></div>';
  tasks.slice(0, 4).forEach(function (t) {
    html += '<div class="task"><div>' + esc(t.id) + ' · ' + esc(t.shot) + '<small>' + esc(t.wf) + ' · ' + esc(t.t) +
      '</small></div><span class="task-state">' + esc(t.status) + '</span></div>';
  });
  html += '</section>';

  /* 下一步建议 */
  html += '<section class="panel"><div class="section-head" style="margin:0 0 12px"><h3>下一步建议</h3></div><div class="checklist">';
  (P.todos || []).forEach(function (td) {
    html += '<div class="checkline"><span class="dot wait">!</span><span>' + esc(td) + '</span></div>';
  });
  html += '</div></section></div></div>';

  /* 常用入口 + 说明 */
  html += '<div class="section-head"><div><h3>常用入口</h3><p>不确定从哪里开始时，可以从这里进入常用操作</p></div></div>' +
    '<div class="quick"><a href="/studio/drama/script"><strong>✍</strong>继续完善剧本</a>' +
    '<a href="/studio/drama/image"><strong>▧</strong>生成下一批图片</a>' +
    '<a href="/studio/drama/video"><strong>▶</strong>继续生成视频</a></div>' +
    '<div class="note">数据来源：《' + esc(P.name) + '》项目数据（' + (window.WJ_SOURCE === "api" ? "后端接口 /api/v1/drama/projects" : "本地快照 project-data.js") + '）· 进度由片段、镜头、音频与成片状态实时汇总 · ' +
    esc(P.updated) + ' 更新</div>';

  document.getElementById("wj-dash").innerHTML = html;

  /* 侧栏底部项目卡 */
  var cur = (window.WJNav && WJNav.current && WJNav.current()) || null;
  var nm = (cur && cur.name) || P.name;
  document.getElementById("wj-dash-foot-name").textContent = "《" + nm + "》";
  document.getElementById("wj-dash-foot-meta").innerHTML =
    "当前项目 · " + esc(P.code) + "<br>" + esc(P.ratio) + " · 单集 " + esc(P.duration);
}

window.wjRenderDashboard = wjRenderDashboard;
wjRenderDashboard();
document.addEventListener("wj:data", wjRenderDashboard);
if (window.WJ_READY && window.WJ_READY.then) window.WJ_READY.then(wjRenderDashboard);
