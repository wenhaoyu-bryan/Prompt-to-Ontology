// Format the engine's facts and outcomes. Never derive a new decision here.
export const pick = (pair, zh, fallback) => pair?.[zh ? 1 : 0] ?? fallback;

const outcomes = {
  eligible: ["Eligible", "可退"], ineligible: ["Ineligible", "不可退"], unknown: ["Undetermined", "无法判定"],
  ready: ["Ready", "可以发布"], blocked: ["Blocked", "暂不可发布"],
  passed: ["Passed", "通过"], failed: ["Failed", "未通过"], skipped: ["Not applicable", "不适用"],
  success: ["Passed", "通过"], failure: ["Failed", "未通过"], in_progress: ["In progress", "进行中"],
  queued: ["Queued", "等待中"], cancelled: ["Cancelled", "已取消"],
};
export const outcome = (status, zh) => pick(outcomes[status], zh, status || "—");

const reasons = {
  within_window: ["Requested within the return window.", "申请时间在退货期内。"],
  outside_window: ["The request came after the return deadline.", "申请时已超过退货截止时间。"],
  missing_delivery: ["No delivery record. The return deadline cannot be calculated.", "缺少签收记录，无法计算退货截止时间。"],
  final_sale: ["Marked final sale at purchase.", "下单时该商品已标记为不可退。"],
  before_delivery: ["The request predates delivery.", "申请时间早于签收时间。"],
  publication_checks_passed: ["The captured evidence meets the publication requirements.", "采集到的证据满足发布要求。"],
  missing_main_push_ci: ["No matching push run for this commit.", "找不到该提交在目标分支上的推送检查记录。"],
  missing_main_head: ["The branch head was not captured.", "缺少目标分支最新提交的记录。"],
  main_advanced: ["The branch head differs from the requested commit.", "目标分支最新提交与待查提交不一致。"],
  ci_failed: ["The CI run failed.", "CI 运行失败。"],
  ci_pending: ["CI is still running.", "CI 尚未结束。"],
  missing_required_check: ["The run is missing a required check.", "缺少必要的检查记录。"],
  required_check_failed: ["A required check failed.", "必要检查未通过。"],
  required_check_pending: ["A required check is incomplete.", "必要检查尚未完成。"],
  missing_version_file: ["A version file is missing.", "缺少版本文件。"],
  version_mismatch: ["Version files disagree.", "各文件中的版本号不一致。"],
  invalid_version: ["The version format is invalid.", "版本号格式无效。"],
  missing_check_policy: ["Required checks were not captured.", "缺少分支保护所需的检查清单。"],
  check_policy_changed: ["The required checks differ from the policy.", "分支保护所需的检查与政策不一致。"],
  missing_tag_history: ["Tag history is missing.", "缺少标签历史。"],
  missing_release_list: ["The release list is missing.", "缺少发布记录。"],
  manual_release_required: ["This version requires a manual release.", "该版本需要手动发布。"],
  tag_without_release: ["A tag already exists without a release.", "标签已存在，未找到对应的发布记录。"],
  release_without_tag: ["The release exists without a matching tag.", "已发布，未找到对应的标签。"],
  tag_policy_failed: ["The tag does not satisfy the version policy.", "标签不符合版本规则。"],
};

export function reasonLabel(code, zh) {
  if (code?.startsWith("rule_failed:")) return (zh ? "未通过 " : "Failed ") + code.slice(12);
  if (code?.startsWith("rule_unknown:")) return (zh ? "证据不足 · " : "Missing evidence for ") + code.slice(13);
  return pick(reasons[code], zh, code);
}

const fields = {
  returnable_item: ["Item eligibility", "商品可退性"], delivered_by_request: ["Request after delivery", "申请晚于或等于签收时间"],
  return_window: ["Base window", "基础退货期限"], delivered_at: ["Delivered", "签收时间"],
  deadline_at: ["Deadline", "截止时间"], requested_at: ["Requested", "申请时间"],
  main_head: ["Branch head", "分支最新提交"], protected_checks: ["Protected checks", "保护检查"],
  unused_version: ["Unused version", "版本未占用"], main_push_ci: ["Push CI", "推送检查"],
  delivery_event: ["Delivery record", "签收记录"],
  effective_from: ["Effective from", "生效时间"], final_sale_excluded: ["Exclude final sale", "排除不可退商品"],
  branch: ["Branch", "分支"], workflow: ["Workflow", "工作流"], required_checks: ["Required checks", "必要检查"],
  policy_id: ["Policy", "政策"], required_check_count: ["Required checks", "必要检查数"],
  repository: ["Repository", "仓库"], capture_age_minutes: ["Capture age (minutes)", "采集时长（分钟）"],
  sku: ["SKU", "商品编码"], elapsed_days: ["Days since delivery", "签收后天数"], version: ["Version", "版本"],
  ci_attempt: ["CI attempt", "CI 运行次数"], return_window_days: ["Return window (days)", "退货期限（天）"],
  final_sale_at_purchase: ["Final sale at purchase", "下单时不可退"],
};
export const fieldName = (key, zh) => pick(fields[key], zh, key);

export function condition(node, zh) {
  if (!node) return zh ? "始终" : "Always";
  if (node.not) return (zh ? "非" : "NOT ") + "(" + condition(node.not, zh) + ")";
  if (node.all || node.any) {
    const op = node.all ? (zh ? " 且 " : " AND ") : (zh ? " 或 " : " OR ");
    return "(" + (node.all || node.any).map((item) => condition(item, zh)).join(op) + ")";
  }
  const symbol = { eq: "=", ne: "≠", in: "∈", lte: "≤", lt: "<", gte: "≥", gt: ">" };
  return [fieldName(node.field, zh), symbol[node.op], JSON.stringify(node.value)].join(" ");
}

export function checks(row) {
  const { evidence, policy } = row;
  return (policy.required_checks || []).map((name) => {
    const run = evidence.run;
    const matches = run && run.head_sha === row.commit && run.branch === policy.branch &&
      run.event === "push" && run.workflow === policy.workflow;
    const job = matches && run.jobs?.find((item) => item.name === name);
    return { name, result: job?.status === "completed" ? job.conclusion : job?.status };
  });
}

function elapsedText(days, zh) {
  const n = Math.abs(days);
  if (n > 0 && n < 1 / 1440) return zh ? "不足 1 分钟" : "less than a minute";
  if (n > 0 && n < 1) return Math.floor(n * 1440) + (zh ? " 分钟" : " min");
  const count = +n.toFixed(2);
  return count + (zh ? " 天" : count === 1 ? " day" : " days");
}

export function explain(row, zh) {
  const { elapsed_days: days, reason_code: code, policy } = row;
  const elapsed = Number.isFinite(days) && days >= 0;
  const window = policy.return_window_days;
  if (code === "version_already_released") {
    const jobs = checks(row);
    const count = jobs.filter((job) => job.result === "success").length;
    const passed = jobs.length ? count + "/" + jobs.length + (zh ? " 项必要检查通过。" : " required checks passed. ") : "";
    return passed + (zh ? "版本 " + row.version + " 已发布，不能重复发布。" : "Version " + row.version + " was already published.");
  }
  if (code.startsWith("rule_")) {
    const rule = row.rule_evaluation?.results.find(({ id }) => code.endsWith(":" + id));
    if (rule?.outcome === "unknown") return zh ? "证据不足，无法判断规则 " + rule.id + "。" : "Insufficient evidence for rule " + rule.id + ".";
    const req = rule?.require;
    if (elapsed && req?.field === "elapsed_days" && req.op === "lte" && req.value >= 0 && days > req.value) {
      const late = elapsedText(days - req.value, zh);
      const limit = elapsedText(req.value, zh);
      const actual = elapsedText(days, zh);
      const base = elapsedText(window, zh);
      return zh
        ? "签收后 " + actual + "申请，仍在 " + base + "的基础退货期内。但 " + rule.id + " 要求在 " + limit + "内申请，已超出 " + late + "。"
        : "Requested " + actual + " after delivery, within the " + base + " allowed by the base policy. Rule " + rule.id + " allows " + limit + ". The request was " + late + " late.";
    }
    if (rule) return zh ? "未满足规则 " + rule.id + " 的要求，需 " + condition(req, zh) + "。" : "Rule " + rule.id + " requires " + condition(req, zh) + ".";
  }
  if (elapsed && ["within_window", "outside_window"].includes(code)) {
    const deadline = elapsedText(window, zh);
    const actual = elapsedText(days, zh);
    const late = elapsedText(days - window, zh);
    if (code === "outside_window" && days > window) {
      return zh ? "签收后 " + actual + "申请，超过 " + policy.policy_id + " 规定的 " + deadline + "期限，已超期 " + late + "。"
        : "Requested " + actual + " after delivery. " + policy.policy_id + " allows " + deadline + ". The request was " + late + " late.";
    }
    if (code === "within_window") return zh ? "签收后 " + actual + "申请，在 " + policy.policy_id + " 规定的 " + deadline + "期限内。"
      : "Requested " + actual + " after delivery, within the " + deadline + " allowed by " + policy.policy_id + ".";
  }
  return reasonLabel(code, zh);
}

// Use POSIX shell quoting even for user-provided IDs beginning with '-'.
const quote = (value) => "'" + String(value).replaceAll("'", "'\\''") + "'";
export function reproduce(data) {
  const row = data.decisions[0];
  const release = data.subject_type === "GitCommit";
  return [
    "p2o check", release ? "release-readiness" : "return-eligibility",
    "--workspace=" + quote(data.workspace), "--approved",
    release ? "--commit=" + quote(row.commit) : "--line=" + quote(row.order_line_id),
    "--at=" + quote(row.requested_at), "--snapshot-id=" + quote(row.snapshot_id),
    "--evaluation-version=" + quote(row.evaluation_version), "--json",
  ].join(" ");
}
