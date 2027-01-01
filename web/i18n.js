'use strict';
// Initialize before ui.js inserts any project data or log lines.
const isEnglish = (() => {
  let preference;
  const override = new URLSearchParams(location.search).get("lang");
  if (override === "en" || override === "zh") return override === "en";
  try { preference = localStorage.getItem('leanharbor.language'); } catch {}
  if (preference === 'zh' || preference === 'en') return preference === 'en';
  return !/^zh\b/i.test(navigator.language);
})();
const tr = (zh, en) => isEnglish ? en : zh;
document.documentElement.lang = tr('zh-CN', 'en');
const languageButton = document.getElementById('language');
languageButton.lang = tr('en', 'zh-CN');
languageButton.textContent = tr('English', '中文');
languageButton.onclick = () => {
  const next = tr('en', 'zh');
  try {
    localStorage.setItem('leanharbor.language', next);
    if (location.search) location.search = ''; else location.reload();
  } catch {
    location.search = '?lang=' + next;
  }
};

const labels = {
  '调度与检查点':'Scheduling and checkpoints', '阶段耗时与检查点':'Stage times and checkpoints',
  '调度时区':'Time zone', '允许开始时间':'Start window opens', '截止时间（不含）':'Closes (exclusive)',
  '可跨午夜。两项留空表示全天。时段和资源条件只限制新任务启动，不中断运行中的验证。':'The window can cross midnight. Leave both times blank for all day. These limits delay new starts without interrupting active runs.',
  '主机 CPU 使用率上限（%）':'Max host CPU usage (%)','主机可用内存下限（MiB）':'Min available host RAM (MiB)', '不限':'No limit',
  '白天为 08:00 至 20:00，其余为夜间。按启动时段选择线程数，留空沿用原设置。':'Day runs start from 08:00 to before 20:00. Other starts use night settings. Leave thread counts blank to inherit.',
  '白天构建线程数':'Day build threads', '白天复检线程数':'Day replay threads',
  '夜间构建线程数':'Night build threads', '夜间复检线程数':'Night replay threads',
  '检查点复用':'Checkpoint reuse', '复用已完成的阶段':'Reuse completed stages',
  '仅复用同一提交下匹配的完整声明检查或内核复检结果。中途打断的复检会从头开始。论文级验证始终重新检查。':'Only matching, completed declaration checks or kernel replays for the same commit can be reused. Interrupted replays restart from the beginning. Paper runs always check afresh.',
  '重试':'Retry',
  '比较记录':'Compare runs','重选基准':'Change base','退出比较':'Exit comparison','证明变化':'Proof changes',
  '关闭比较':'Close comparison','交换比较方向':'Swap runs','搜索定理、模块或命题':'Search theorems, modules or types',
  '变化类别':'Change category',
  '证明保护':'Proof safeguards','快速验证跳过证明保护。请选择包含声明审计的模式。':'Quick builds skip safeguards. Choose a mode that audits declarations.',
  '基准修订记录':'Baseline revisions', '解除锁定':'Unlock baseline','主定理':'Main theorems','保护的定义（def / abbrev）':'Protected definitions (def / abbrev)',
  '每行一个完整名称。仅监控时检查声明是否存在，锁定后比较定理类型及所选定义的类型和内容。':'One qualified name per line. Monitoring checks presence. Lock a baseline to compare theorem types and the types and bodies of selected definitions.',
  '公理白名单':'Axiom allowlist','仅报告':'Report only','限制主定理':'Enforce for main theorems','限制所有定理':'Enforce for all theorems','允许的公理':'Allowed axioms',
  '每行一个公理名。留空表示不允许依赖任何公理。不能放行 sorryAx。':'One axiom per line. An empty list blocks every axiom. You cannot allow sorryAx.',
  '源码覆盖范围':'Source coverage','检查必审模块':'Require selected modules','检查全部未排除的源码':'Require all included sources',
  '必审模块':'Required modules','排除路径（可选）':'Excluded paths (optional)',
  '每行一个相对仓库根目录的路径模式。排除路径只影响覆盖统计，不能跳过必审模块。':'One repository-relative glob per line. Exclusions affect coverage only. Required modules remain mandatory.',
  '验证模式':'Verification mode', '队列策略':'Queue policy', '已取消':'Cancelled', '队列':'Queue',
  '留空沿用分支目标':'Leave blank for branch targets', '发现未完成证明或定义时':'On unfinished proofs or definitions',
  '加入队列':'Add to queue','验证队列':'Verification queue','关闭队列':'Close queue','清空等待队列':'Clear waiting jobs',
  '缓存':'Cache', '项目缓存':'Project cache', '重新扫描':'Rescan', '关闭缓存管理':'Close cache manager',
  '分支总占用':'Branch total', '工作目录':'Workspaces', '编译产物':'Build outputs',
  '项目依赖':'Dependencies', '源码及其他':'Source and other files',
  '共享工具链（另计）':'Shared toolchains (separate)', '磁盘可用 / 总容量':'Disk free / total',
  '清理编译产物':'Clear build outputs', '清理全部项目缓存':'Clear all project cache',
  '保留工作副本和依赖，下次验证时重新编译。':'Keep checkouts and dependencies. The next run will rebuild the project.',
  '移除此分支所有目标的工作副本、依赖和编译产物。':'Remove checkouts, dependencies and build outputs for every target on this branch.',
  '预计释放':'Estimated space to free', '确认清理':'Confirm cleanup',
  '共享工具链、镜像、凭据和验证报告都会保留。':'Shared toolchains, mirrors, credentials and verification reports will be kept.',
  '外观':'Appearance', '跟随系统':'System', '浅色':'Light', '深色':'Dark',
  '调整本次时限':'Adjust time limits', '加 1 小时':'+1 hour', '加 4 小时':'+4 hours',
  '仅影响本次验证，从各阶段原起点计时。':'Only this run changes. Each limit is measured from its original start.',
  '应用到本次':'Apply to this run',
  '清空历史':'Clear history', '清空验证历史':'Clear verification history', '删除范围':'Scope',
  '当前筛选结果（所有分页）':'Filtered results (all pages)', '全部历史记录':'All history',
  '相关历史日志和报告也会删除。此操作无法撤销。':'This also deletes the associated historical logs and reports. This action cannot be undone.',
  '同时清除对应的工作台状态和日志。运行中和排队的任务、证明基准及构建缓存会保留。':'Matching dashboard results and logs will also be cleared. Running and queued jobs, proof baselines and build caches are preserved.',
  '重新预览':'Preview again', '确认删除':'Delete records',
  '下载 OpenAPI 规范':'Download OpenAPI spec',
  '关于':'About', '关于 LeanHarbor':'About LeanHarbor',
  '版本与依赖':'Versions and dependencies', '仓库版本与依赖':'Repository versions and dependencies',
  '自托管的 Lean 4 验证服务。自动跟踪 GitHub 分支，构建项目并审计证明。':'Self-hosted Lean 4 verification. Track GitHub branches, build projects and audit proofs automatically.',
  '运行镜像':'Running image', '检查更新':'Check for updates',
  '在工作台添加仓库后，可在这里查看依赖版本。':'Add a repository on the dashboard to see its dependencies here.',
  'Lean 与 Mathlib 版本策略':'Lean and Mathlib version policy',
  '仅验证仓库锁定版本':'Verify pinned versions only',
  '自动试跑最新稳定版':'Automatically test the latest stable release',
  '自动试跑最新版（含 RC）':'Automatically test the latest release (including RCs)',
  '新版本在独立环境中试跑，不修改源仓库或常规验证结果。仅更改此策略不会重跑锁定版本。':'New versions run in isolation and leave the source repository and regular results unchanged. Changing only this policy will not rerun pinned versions.',
  '试跑日志':'Trial log', '试跑日志只显示末尾部分。':'Only the end of the trial log is shown.',
  '依赖清单':'Dependencies',
  '资源与超时':'Resources and timeouts',
  '仅改这些设置不会触发重跑，从本分支下次验证起生效。留空沿用默认设置。容器的 CPU 和内存上限请在 Compose 中修改。':'Changing only these settings will not trigger a rerun. They take effect on the next run of this branch. Leave blank for defaults. Set container CPU and memory limits in Compose.',
  '构建线程数':'Build threads', '复检线程数':'Replay threads', '沿用构建线程数':'Same as build',
  '总超时（秒）':'Run timeout (s)', '复检超时（秒）':'Replay timeout (s)', '仅受总超时限制':'Run timeout only',
  '复检无新模块预警（秒）':'Warn after no new module output (s)',
  '超过预警时间只提示，不会终止复检。总超时始终有效。':'This warning leaves replay running. The overall run timeout always applies.',
  'LeanHarbor · 验证工作台':'LeanHarbor · Dashboard',
  '页面':'Pages', '工作台':'Dashboard', '验证历史':'History', '实时更新':'Live', '退出':'Sign out',
  '登录 LeanHarbor':'Sign in to LeanHarbor',
  '管理 Lean 4 仓库，查看验证进度和日志。':'Manage Lean 4 repositories, track builds and read logs.',
  '管理密码':'Admin password', '输入管理密码':'Enter your admin password', '进入工作台':'Sign in',
  '验证工作台':'Dashboard', '添加仓库':'Add repository',
  '连接第一个 Lean 仓库':'Connect your first Lean repository',
  '添加可信的 GitHub 分支，自动拉取并验证最新提交。':'Add a trusted GitHub branch to automatically fetch and verify new commits.',
  '仓库列表':'Repositories', '搜索仓库或分支':'Search repositories or branches',
  '查看历史':'View history', '立即验证':'Verify now', '编辑仓库':'Edit repository',
  '长时间未更新，请检查网络和验证日志。':'No recent progress. Check the network and verification log.',
  '验证日志':'Verification log', '仅错误':'Errors only', '跟随':'Follow', '复制日志':'Copy log',
  '下载日志':'Download log', '实时验证日志':'Live verification log', '刷新':'Refresh',
  '仓库':'Repository', '全部仓库':'All repositories', '分支':'Branch', '全部分支':'All branches',
  '验证结果':'Result', '全部结果':'All results', '已通过':'Passed', '验证失败':'Failed',
  '验证中':'Running', '已中断':'Interrupted', '提交 SHA':'Commit SHA', '输入提交号前缀':'SHA prefix',
  '重置筛选':'Reset filters', '仓库与分支':'Repository and branch', '提交':'Commit',
  '开始时间':'Started', '耗时':'Duration', '尝试':'Attempt', '上一页':'Previous', '下一页':'Next',
  '导出与分享':'Export and share', '关闭导出与分享':'Close export and sharing',
  '离线验证报告':'Offline verification report', '脱敏导出':'Redact downloads', 'SVG 徽章':'SVG badge',
  '原始验证记录':'Raw run data', '包含日志和项目详情，未经脱敏。':'Includes unredacted logs and project details.',
  '下载原始 JSON':'Download raw JSON', '只读分享':'Read-only sharing',
  '持有链接且能访问此服务器的人可查看脱敏报告和徽章。链接到期或撤销后失效。':'Anyone with the link and access to this server can view the redacted report and badge until expiry or revocation.',
  '有效期（小时）':'Hours until expiry', '创建链接':'Create link', '链接仅显示一次，请在关闭前复制。':'These links appear only once. Copy them before closing.',
  '报告':'Report', '徽章':'Badge', '复制报告链接':'Copy report URL', '复制徽章链接':'Copy badge URL', '有效链接':'Active links',
  '验证详情':'Run details', '关闭验证详情':'Close run details',
  '当前只显示日志末尾，下载也仅包含这部分。':'Only the end of the log is shown and included in the download.',
  '日志开头已截断，下载仅包含保留的内容。':'The start of this log was truncated. Downloads contain only the retained text.',
  '问题定位':'Diagnostics', '证明审计':'Proof audit', '定理浏览器':'Theorems', '关闭编辑器':'Close editor',
  'GitHub 仓库':'GitHub repository', 'owner/repository 或 GitHub 链接':'owner/repository or GitHub URL',
  '轮询间隔（秒）':'Poll interval (seconds)', '私有仓库令牌':'Private repository token',
  '创建 GitHub 细粒度令牌 ↗':'Create a fine-grained GitHub token',
  '，仅授权此仓库的 Contents 只读权限。令牌由同步服务使用，保存后不会在面板显示。':' with read-only Contents access to this repository. The sync service uses it. Saved tokens are never displayed.',
  '当前使用 HTTP，令牌会以明文传输。建议先切换到 HTTPS 或通过 localhost 访问。':'HTTP sends tokens in plain text. Switch to HTTPS or localhost before entering a token.',
  'GitHub 令牌':'GitHub token', '仅用于拉取私有仓库':'Only used to fetch private repositories',
  '保存时删除此分支的令牌':'Delete the token for this branch on save',
  'Lake 构建目标':'Lake build targets', '留空使用默认目标，多个目标用空格分隔':'Space-separated targets or leave blank for defaults',
  '严格模式':'Strict mode',
  '严格模式下阻止通过的警告':'Warnings that fail strict checks',
  '项目及来源不明的警告':'Project and unknown sources',
  '全部警告（含第三方依赖）':'All sources, including dependencies',
  '此设置只影响构建警告。未完成证明、公理和内核复检仍按验证策略检查。':'Only build warnings are affected. Your verification policy still governs unfinished proofs, axioms and kernel replay.',
  'Mathlib 缓存':'Mathlib cache', '自动检测':'Auto-detect', '启用':'On', '关闭':'Off',
  '内核复检（LEANCHECKER）':'Kernel replay (LEANCHECKER)', '继承容器设置':'Use container setting',
  '自动 · 有工具时复检':'Auto · Replay if available', '强制开启 · 缺少工具时失败':'Required · Fail if unavailable',
  '关闭额外复检':'Off · Skip extra replay',
  '仅影响此分支下次验证。关闭后仍会执行 Lean 编译和声明审计。':'Applies to the next run on this branch. Compilation and declaration checks still run when replay is off.',
  '自定义验证步骤':'Custom checks',
  '常规验证通过后，在项目根目录依次执行，任一步失败即停止。最多 64 步，仅支持仓库内的 Bash 和 Python 脚本。Python 使用 -I -B。请勿填写密钥、引号或管道。':'Run up to 64 Bash or Python scripts from this repository after standard checks pass. Commands run from the project root and stop on the first failure. Python uses -I -B. Omit secrets, quotes and pipes.',
  '每行一条命令':'One command per line', '导入文本文件':'Import text file',
  '仅添加可信的仓库和分支，构建过程会执行项目代码。':'Builds execute project code. Only add trusted repositories and branches.',
  '移除仓库':'Remove', '取消':'Cancel', '保存':'Save'
};
if (isEnglish) {
  const walker = document.createTreeWalker(document, NodeFilter.SHOW_TEXT);
  while (walker.nextNode()) {
    const node = walker.currentNode, key = node.data.trim();
    if (Object.hasOwn(labels, key)) node.data = node.data.replace(key, labels[key]);
  }
  for (const attr of ['title', 'aria-label', 'placeholder']) {
    for (const element of document.querySelectorAll('[' + attr + ']')) {
      const key = element.getAttribute(attr);
      if (Object.hasOwn(labels, key)) element.setAttribute(attr, labels[key]);
    }
  }
}

const errorsEn = {
  '请在 .env 中设置至少 12 位的 WEB_PASSWORD，然后重新创建 web 容器。':'Set WEB_PASSWORD to at least 12 characters in .env and recreate the web container.',
  '尝试次数过多，请一分钟后再试':'Too many attempts. Try again in one minute.',
  '管理密码不正确':'Incorrect admin password.',
  '字段无效或过长':'Invalid or oversized field.',
  '请只在专用令牌栏填写 GitHub 令牌':'Enter GitHub tokens in the dedicated token field only.',
  '轮询间隔必须是正整数':'Enter a positive integer for the poll interval.',
  '分支名称无效':'Invalid branch name.',
  '仓库已移除，请刷新页面':'Repository removed. Refresh the page.',
  '未知操作':'Unknown action.',
  '该仓库的这个分支已在列表中':'This branch is already monitored.',
  '令牌设置无效':'Invalid token settings.',
  '请求格式无效':'Invalid request format.',
  '配置或凭据写入失败，请检查 registry 和 credentials 数据卷的挂载与权限。':'Could not save settings or credentials. Check the registry and credentials volume mounts and permissions.',
  '无效的凭据引用':'Invalid credential reference.',
  '请使用 GitHub 的只读个人访问令牌，勿填写网址、密码或 API_TOKEN':'Enter a read-only GitHub personal access token. Do not use a URL, password or API_TOKEN.',
  '找不到此项目的凭据，请检查 credentials 卷或重新设置令牌':'Missing credentials. Check the credentials volume or set the token again.',
  '缺少脚本路径':'Missing script path.',
  '请使用仓库内 .sh 或 .py 脚本的相对路径':'Use a relative path to a .sh or .py file in the repository.',
  '解释器与脚本扩展名不匹配':'Interpreter and script extension do not match.',
  '参数仅支持简单名称、数字和 --选项，不支持 shell 表达式':'Use simple names, numbers and --options. Shell expressions are unsupported.',
  '附加检查应为不超过 8192 字符的文本':'Enter up to 8192 characters for custom checks.',
  '请使用 ASCII 字符':'Use ASCII characters.',
  '附加检查最多 64 步':'Use at most 64 custom steps.',
  '附加检查补全解释器后超过 8192 字符':'Custom checks exceed 8192 characters after adding interpreters.'
};
const errorsZh = {
  'Wait for verification to finish':'请等待验证结束。',
  'Revoke an existing link before creating another':'已达到分享上限，请先撤销一个有效链接。',
  'Expected a lifetime of 1 to 720 hours':'有效期应为 1 至 720 小时。',
  'Record not found':'未找到该记录。',
  'Dashboard session required':'请登录面板后再试。',
  'Invalid schedule timezone':'调度时区无效，请填写 UTC 或 Asia/Taipei 等时区名称。',
  'Invalid schedule setting':'调度设置无效。',
  'Expected checkpoint_mode off or reuse':'请选择有效的检查点复用方式。',
  'Enter two different schedule times in HH:MM format':'请填写两个不同的时间，或将两项都留空。',
  'Protected declaration missing or invalid baseline':'受保护声明缺失或基准无效。',
  'Invalid baseline request':'基准请求无效。',
  'Invalid baseline snapshot':'基准快照校验失败。',
  'Unknown baseline revision':'找不到这条基准修订记录。',
  'Baseline archive unavailable':'无法读取基准存档。',
  'Enter a baseline review reason (1–512 characters)':'请填写更换基准的原因（1–512 个字符）。',
  'Protected names do not match this revision':'受保护名称与该修订不一致。',
  'Audit identity mismatch':'审计记录标识不匹配。',
  'Use repository-relative exclusion patterns':'排除路径须相对于仓库根目录。',
  'No Lean sources in coverage scope':'覆盖范围内没有 Lean 源码。',
  'sorryAx cannot be approved':'白名单中不能包含 sorryAx。',
  'Main theorem axiom checks require a main theorem':'限制主定理的公理依赖时请至少填写一个主定理。',
  'Required module checks need at least one module':'请至少填写一个必审模块。',
  'Unlock the baseline before changing the branch or protected names':'请先解除基准锁定，再修改分支或受保护的名称。',
  'Baseline changed. Refresh and try again.':'基准已变化，请刷新后重试。',
  'Select a passing audit with matching protected names':'请选择受保护名称一致且审计通过的记录。',
  'A protected name cannot be both a theorem and a definition':'同一名称不能同时作为主定理和受保护的定义。',
  'Protected definitions require a main theorem':'保护定义时请至少填写一个主定理。',
  'Branch changed. Refresh and select the commit again.':'分支已更新，请重新打开验证窗口。',
  'Branch is paused':'分支已暂停，请先恢复监控。',
  'Wait for the first branch sync':'请等待分支首次同步完成。',
  'Invalid Lake targets':'Lake 构建目标无效。',
  'TARGETS accepts Lake targets only':'请仅填写 Lake 构建目标，不能包含命令行选项。',
  'No closing quotation':'构建目标的引号未闭合。',
  'Invalid verification options':'验证选项无效。',
  'Queue item is no longer waiting':'任务已离开等待队列。',
  'Queue item changed or already finished':'任务已变化或结束。',
  'Unknown project':'仓库已移除，请刷新页面。',
  'Unfinished proof or definition (sorryAx)':'存在未完成的证明或定义（sorryAx）。',
  'Cancelled by user':'用户已取消任务。',
  'Run changed. Refresh and try again.':'本轮已结束或设置已更新，请刷新。',
  'Use 60 to 604800 seconds.':'时限范围为 60 至 604800 秒。',
  'Leave at least 10 seconds remaining.':'调整后至少应剩余 10 秒。',
  'Awaiting verifier confirmation.':'上一项调整正在等待验证器确认。',
  'Use a dashboard session without an API token':'请通过已登录的工作台清空历史，不能使用 API 令牌。',
  'Invalid history cleanup request':'清空请求无效，请重新预览。',
  'Invalid history filters':'筛选条件无效，请检查后重试。',
  'Invalid SHA prefix':'提交号前缀无效。',
  'History changed or confirmation expired. Preview again.':'历史记录已变化或确认已过期，请重新预览。',
  'Could not update verification history':'无法更新验证历史，请稍后重试。'
};
function localizeError(text) {
  if (!isEnglish && text?.startsWith('Replay timeout reached.')) return '达到复检单独时限。请增加或清空复检超时。';
  if (!isEnglish && text?.startsWith('Run timeout reached during replay.')) return '内核复检时已用完总时限。请增加总超时。';
  if (!isEnglish) {
    const labels={'Unapproved axiom dependencies':'未获准的公理依赖','Main theorem not audited':'未审计的主定理',
      'Required modules not audited':'未审计的必审模块','Sources not audited':'未审计的源码','Ambiguous sources':'匹配不明确的源码'};
    const issue=/^(.+?)( \(\d+\))?: (.+)$/.exec(text);
    if(issue && Object.hasOwn(labels,issue[1])) return labels[issue[1]]+(issue[2]||'')+' · '+issue[3];
    const guard=/^(definition|theorem) (.+): (missing|changed)$/.exec(text);
    if(guard) return (guard[1]==='definition'?'定义':'定理')+' '+guard[2]+(guard[3]==='missing'?' 缺失':' 已变化');
    const fields={main_theorems:'主定理',protected_definitions:'保护的定义',allowed_axioms:'允许的公理',
      required_modules:'必审模块',exclude_paths:'排除路径',axiom_policy:'公理白名单',coverage_policy:'源码覆盖范围'};
    const reasons={'Invalid or oversized':'格式无效或超过 8192 字节','At most 32 names in':'最多填写 32 个名称',
      'Invalid control character in':'含有无效控制字符','Expected one Lean name per line in':'每行请填写一个 Lean 名称','Invalid':'设置无效'};
    const field=/^(.+) ([a-z_]+)$/.exec(text);
    if(field && Object.hasOwn(fields,field[2]) && Object.hasOwn(reasons,field[1]))
      return fields[field[2]]+' · '+reasons[field[1]];
    return Object.hasOwn(errorsZh, text) ? errorsZh[text] : text;
  }
  if (!text) return text;
  const line = /^附加检查第 (\d+) 行：(.*)$/.exec(text);
  if (line) return 'Custom check, line ' + line[1] + ' · ' + localizeError(line[2]);
  return Object.hasOwn(errorsEn, text) ? errorsEn[text] : text;
}
