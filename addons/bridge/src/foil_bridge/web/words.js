// Page words. Chinese when the language starts with zh, else English.
// Goal and task text is not in this table: it stays as the lead wrote it.

export const TABLE = {
  "en": {
    "needs_you": "Waiting for you",
    "moving": "Moving",
    "waiting": "Waiting on others",
    "stalled": "Stopped",
    "finished": "Finished",
    "unclear": "Can't tell",
    "question": "Asked {time}",
    "followup": "Finished, with a question left",
    "answered": "Answered, waiting for the lead",
    "answer_unread": "The lead has not picked up your answer",
    "running": "{seat} on {task}",
    "lead": "The lead is working",
    "wait": "{on}, next check {time}",
    "master": "Waiting on the master",
    "check_overdue": "Check was due {time}",
    "no_check_time": "Waits on {on}, no check time",
    "blocked": "Blocked, no reason given",
    "quiet": "Quiet for {duration}",
    "master_quiet": "The master has not answered",
    "seat_down": "{seat} stopped",
    "paused": "Paused",
    "done_pass": "Met",
    "done_fail": "Not met",
    "done_dropped": "Dropped",
    "done": "Result not recorded",
    "refused": "status.md can't be read at line {n}",
    "oversized": "status.md is too large",
    "unreadable": "status.md can't be read",
    "no_status": "No status.md yet",
    "linked": "A board path is a symlink",
    "error": "This goal could not be read",
    "since_you_left": "Since you left",
    "needs_you_heading": "Needs you",
    "goals": "Goals",
    "nothing_needs_you": "Nothing needs you.",
    "show_all": "Show all",
    "got_it": "Got it",
    "finished_n": "Finished ({n})",
    "loading": "Loading.",
    "home": "Home",
    "conversation": "Conversation",
    "more": "More",
    "now": "Now",
    "next": "Next",
    "wait_label": "Wait",
    "result": "Result",
    "timeline": "Timeline",
    "earlier": "{n} earlier",
    "empty_goals": "No goal.",
    "merge_approve": "Merge this fleet",
    "or_reply": "Or reply in words",
    "send_reply": "Send this reply",
    "recommended": "Recommended: {text}",
    "load_failed": "The result could not be loaded.",
    "refused_page": "This machine refused the page.",
    "try_again": "Try again",
    "stale_from": "From {time}.",
    "just_now": "just now",
    "minutes": "{n} min ago",
    "hours": "{n} h ago",
    "days": "{n} d ago",
    "in_minutes": "in {n} min",
    "in_hours": "in {n} h",
    "in_days": "in {n} d",
    "duration_minutes": "{n} min",
    "duration_hours": "{n} h",
    "duration_days": "{n} d",
    "asked": "Asked",
    "dispatched": "Sent",
    "returned": "Returned",
    "decided": "Decided",
    "seat": "Seat",
    "merged": "Merged",
    "status": "Status",
    "change_finished": "Finished",
    "change_asked": "Asked",
    "change_blocked": "Blocked",
    "change_returned": "Returned",
    "change_decided": "Decided",
    "change_seat": "Paused",
    "change_merged": "Merged",
    "show_full_goal": "Show full goal",
    "hide_full_goal": "Hide full goal",
    "show_full_question": "Show full question",
    "hide_full_question": "Hide full question",
    "seats": "Seats",
    "evidence": "Evidence",
    "controls": "Controls",
    "pause": "Pause",
    "resume_fleet": "Resume fleet",
    "nothing_waiting": "Nothing is waiting on you.",
    "all_questions": "All questions ({n})",
    "answered_short": "Answered, waiting for the lead",
    "crumb_home": "‹ Home",
    "goal_heading": "Goal",
    "no_seat": "No seat.",
    "why": "Why",
    "none": "None.",
    "merge_into": "Merge into {into}",
    "questions": "Questions"
  },
  "zh": {
    "needs_you": "等你",
    "moving": "在推进",
    "waiting": "等别人",
    "stalled": "停了没人动",
    "finished": "已结束",
    "unclear": "看不清",
    "question": "{time}问的",
    "followup": "已结束，还有问题等你定",
    "answered": "已答复，等 Lead",
    "answer_unread": "你答复了，Lead 还没接",
    "running": "{seat} 在做 {task}",
    "lead": "Lead 在处理",
    "wait": "{on}，{time}复查",
    "master": "等 Master",
    "check_overdue": "该在{time}复查，过了",
    "no_check_time": "在等{on}，没写复查时间",
    "blocked": "卡住了，没写原因",
    "quiet": "{duration}没动静",
    "master_quiet": "Master 还没答",
    "seat_down": "{seat} 停了",
    "paused": "已暂停",
    "done_pass": "达标",
    "done_fail": "未达标",
    "done_dropped": "取消",
    "done": "没写结果",
    "refused": "status.md 第 {n} 行读不了",
    "oversized": "status.md 太大",
    "unreadable": "status.md 读不了",
    "no_status": "还没有 status.md",
    "linked": "看板路径是符号链接",
    "error": "这个目标读不了",
    "since_you_left": "离开之后",
    "needs_you_heading": "等你",
    "goals": "目标",
    "nothing_needs_you": "没有要你定的。",
    "show_all": "全部",
    "got_it": "知道了",
    "finished_n": "已结束（{n}）",
    "loading": "加载中。",
    "home": "首页",
    "conversation": "对话",
    "more": "更多",
    "now": "现在",
    "next": "下一步",
    "wait_label": "在等",
    "result": "结果",
    "timeline": "经过",
    "earlier": "还有 {n} 条",
    "empty_goals": "没有目标。",
    "merge_approve": "合并这个舰队",
    "or_reply": "或用文字回复",
    "send_reply": "发送这条回复",
    "recommended": "建议：{text}",
    "load_failed": "结果没能加载。",
    "refused_page": "这台机器拒绝了页面。",
    "try_again": "再试一次",
    "stale_from": "来自 {time}。",
    "just_now": "刚刚",
    "minutes": "{n} 分钟前",
    "hours": "{n} 小时前",
    "days": "{n} 天前",
    "in_minutes": "{n} 分钟后",
    "in_hours": "{n} 小时后",
    "in_days": "{n} 天后",
    "duration_minutes": "{n} 分钟",
    "duration_hours": "{n} 小时",
    "duration_days": "{n} 天",
    "asked": "提问",
    "dispatched": "派出",
    "returned": "交回",
    "decided": "决定",
    "seat": "席位",
    "merged": "已合并",
    "status": "状态",
    "change_finished": "已结束",
    "change_asked": "提问",
    "change_blocked": "卡住",
    "change_returned": "交回",
    "change_decided": "决定",
    "change_seat": "已暂停",
    "change_merged": "已合并",
    "show_full_goal": "显示完整目标",
    "hide_full_goal": "收起目标",
    "show_full_question": "显示完整问题",
    "hide_full_question": "收起问题",
    "seats": "席位",
    "evidence": "依据",
    "controls": "控制",
    "pause": "暂停",
    "resume_fleet": "恢复舰队",
    "nothing_waiting": "没有在等你的事。",
    "all_questions": "全部问题（{n}）",
    "answered_short": "已答复，等 Lead",
    "crumb_home": "‹ 首页",
    "goal_heading": "目标",
    "no_seat": "没有席位。",
    "why": "原因",
    "none": "无。",
    "merge_into": "合并到 {into}",
    "questions": "问题"
  }
};

export const MARKS = {
  "needs_you": "!",
  "moving": "→",
  "waiting": "…",
  "stalled": "■",
  "finished": "✓",
  "unclear": "?"
};

export function pickLang(tag) {
  const text = String(tag || "").toLowerCase();
  return text.startsWith("zh") ? "zh" : "en";
}

export function pageLang() {
  const html = document.documentElement.getAttribute("lang") || "";
  if (html) return pickLang(html);
  return pickLang(navigator.language || "en");
}

export function applyLang(tag) {
  const lang = pickLang(tag || navigator.language || "en");
  document.documentElement.lang = lang === "zh" ? "zh" : "en";
  return lang;
}

export function word(code, vars, lang) {
  const chosen = lang || pageLang();
  const table = TABLE[chosen] || TABLE.en;
  let text = table[code];
  if (text === undefined) text = TABLE.en[code];
  if (text === undefined) return String(code || "");
  const values = vars || {};
  return text.replace(/\{([a-z_]+)\}/g, (_, key) =>
    values[key] === undefined || values[key] === null ? "" : String(values[key]),
  );
}

export function relative(stamp, now) {
  if (!stamp) return "";
  const then = Date.parse(stamp);
  if (Number.isNaN(then)) return stamp;
  const delta = ((now || Date.now()) - then) / 1000;
  const age = Math.abs(delta);
  const ahead = delta < 0;
  if (age < 60) return word("just_now");
  if (age < 3600) {
    return word(ahead ? "in_minutes" : "minutes", { n: Math.floor(age / 60) });
  }
  if (age < 86400) {
    return word(ahead ? "in_hours" : "hours", { n: Math.floor(age / 3600) });
  }
  return word(ahead ? "in_days" : "days", { n: Math.floor(age / 86400) });
}

export function duration(seconds) {
  const age = Math.max(0, Number(seconds) || 0);
  if (age < 3600) return word("duration_minutes", { n: Math.max(1, Math.floor(age / 60)) });
  if (age < 86400) return word("duration_hours", { n: Math.floor(age / 3600) });
  return word("duration_days", { n: Math.floor(age / 86400) });
}
