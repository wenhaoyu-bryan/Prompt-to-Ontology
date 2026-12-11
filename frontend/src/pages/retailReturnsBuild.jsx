import { useEffect, useState } from "react";
import { Alert, Button, Input, Modal, Skeleton, Tag, Typography } from "antd";
import { ArrowLeftOutlined, ReloadOutlined, UploadOutlined } from "@ant-design/icons";
import { useTranslation } from "react-i18next";
import { Link, useSearchParams } from "react-router-dom";
import { api } from "../providers/dataProvider";
import "./retailReturns.css";
import "./retailReturnsBuild.css";

const BUILD_API = "/retail-returns/build";

function errorMessage(error, fallback) {
  const detail = error.response?.data?.detail;
  return typeof detail === "string" ? detail : detail?.message || fallback;
}

function UploadSources({ zh }) {
  const [sources, setSources] = useState([]);
  const [uploading, setUploading] = useState(false);
  const [error, setError] = useState("");
  const prompt = [
    zh
      ? "请用这些已上传的来源构建退货本体草稿，预览校验并在通过后提交审核。请返回网页审核链接。"
      : "Use these uploaded sources to build a returns ontology draft. Validate the preview, submit it for review if it passes, and share the review link.",
    ...sources.map(({ name, kind, id }) => `${name} (${kind}): ${id}`),
  ].join("\n");

  async function upload(event) {
    event.preventDefault();
    if (uploading) return;
    const form = event.currentTarget;
    setUploading(true);
    setError("");
    try {
      const { data } = await api.post(`${BUILD_API}/sources`, new FormData(form));
      setSources((previous) => [
        ...new Map([...previous, ...data.sources].map((source) => [source.id, source])).values(),
      ]);
      form.reset();
    } catch (err) {
      setError(errorMessage(err, zh ? "无法上传来源。" : "Sources could not be uploaded."));
    } finally {
      setUploading(false);
    }
  }

  return (
    <>
      <section className="rrb-section" aria-labelledby="rrb-sources">
        <h2 id="rrb-sources">{zh ? "上传来源" : "Upload sources"}</h2>
        <p id="rrb-file-help">
          {zh
            ? "上传数据库定义（SQL/DDL）、退货政策（Markdown），以及订单、订单明细和履约事件（CSV）。"
            : "Upload a schema (SQL/DDL), a returns policy (Markdown), and CSVs for orders, order lines, and fulfillment events."}
        </p>
        <form className="rrb-actions" onSubmit={upload}>
          <input
            aria-label={zh ? "选择来源文件" : "Choose source files"}
            aria-describedby="rrb-file-help"
            type="file"
            name="files"
            accept=".sql,.ddl,.md,.csv"
            multiple
            required
          />
          <Button type="primary" htmlType="submit" icon={<UploadOutlined aria-hidden="true" />} loading={uploading}>
            {zh ? "上传" : "Upload"}
          </Button>
        </form>
        {error && <Alert type="error" showIcon title={error} />}
      </section>
      {sources.length > 0 && (
        <section className="rrb-section" aria-labelledby="rrb-agent">
          <h2 id="rrb-agent">{zh ? "交给 Agent" : "Give these sources to your agent"}</h2>
          <p>
            {zh
              ? "在已连接本地 MCP 的 Codex 对话中粘贴以下内容。审核链接由 Agent 返回。"
              : "Paste the instructions below into Codex with the local MCP server connected. Your agent returns the review link."}
          </p>
          <Typography.Paragraph className="rrb-prompt" copyable={{ text: prompt }}>
            {prompt}
          </Typography.Paragraph>
        </section>
      )}
    </>
  );
}

function outcomeLabel(status, zh) {
  const labels = {
    eligible: zh ? "可退货" : "Eligible",
    ineligible: zh ? "不可退货" : "Ineligible",
    unknown: zh ? "无法判定" : "Undetermined",
  };
  return labels[status] ?? "—";
}

function DefinitionList({ definitions, zh }) {
  if (!definitions || (!definitions.objects?.length && !definitions.relationships?.length)) return null;
  return (
    <section className="rrb-section" aria-labelledby="rrb-definitions">
      <h2 id="rrb-definitions">{zh ? "对象与关系" : "Objects and relationships"}</h2>
      <div className="rrb-definition-grid">
        <div>
          <h3>{zh ? "对象" : "Objects"}</h3>
          <ul className="rrb-list">
            {definitions.objects?.map((object) => (
              <li key={object.name}>
                <strong>{object.name}</strong>
                <p><code>{object.table}</code></p>
                {object.fields && (
                  <dl className="rrb-mappings">
                    {Object.entries(object.fields).map(([field, column]) => (
                      <div key={field}><dt>{field}</dt><dd><code>{column}</code></dd></div>
                    ))}
                  </dl>
                )}
              </li>
            ))}
          </ul>
        </div>
        <div>
          <h3>{zh ? "关系" : "Relationships"}</h3>
          <ul className="rrb-list">
            {definitions.relationships?.map((relation) => (
              <li key={JSON.stringify([relation.source, relation.source_column, relation.target, relation.target_column])}>
                <strong>{relation.source} → {relation.target}</strong>
                <p><code>{relation.source_column}</code> → <code>{relation.target_column}</code></p>
              </li>
            ))}
          </ul>
        </div>
      </div>
    </section>
  );
}

function Preview({ preview, published, zh }) {
  const sources = Object.entries(preview.policy_sources ?? {});
  const caseImpact = new Map((preview.impact ?? []).map((result) => [result.id, result]));
  return (
    <>
      {preview.issues?.length > 0 && (
        <section className="rrb-section" aria-labelledby="rrb-issues">
          <h2 id="rrb-issues">{zh ? "阻塞问题" : "Blocking issues"}</h2>
          <ul className="rrb-list">
            {preview.issues.map((issue, index) => (
              <li key={`${issue.code}-${index}`}>
                <strong>{issue.message}</strong> <code>{issue.code}</code>
              </li>
            ))}
          </ul>
        </section>
      )}
      <DefinitionList definitions={preview.definitions} zh={zh} />
      {sources.length > 0 && (
        <section className="rrb-section" aria-labelledby="rrb-policy">
          <h2 id="rrb-policy">{zh ? "政策依据" : "Policy evidence"}</h2>
          <ul className="rrb-list">
            {sources.map(([policyId, source]) => (
              <li key={policyId}>
                <strong>{policyId}</strong>
                <p><code>{source.file}{source.start_line && `:${source.start_line}`}{source.end_line > source.start_line && `–${source.end_line}`}</code></p>
                {source.excerpt && <blockquote>{source.excerpt}</blockquote>}
              </li>
            ))}
          </ul>
        </section>
      )}
      {preview.cases?.length > 0 && (
        <section className="rrb-section" aria-labelledby="rrb-cases">
          <h2 id="rrb-cases">{zh ? "验收与变更影响" : "Acceptance and change impact"}</h2>
          <div className="rrb-table-scroll" role="region" aria-labelledby="rrb-cases" tabIndex={0}>
            <table className="rrb-table">
              <thead>
                <tr>
                  <th scope="col">{zh ? "验收题 / 订单明细" : "Case / order line"}</th>
                  <th scope="col">{zh ? "当前版本" : "Current version"}</th>
                  <th scope="col">{zh ? "草稿结果" : "Draft result"}</th>
                  <th scope="col">{zh ? "验收" : "Acceptance"}</th>
                </tr>
              </thead>
              <tbody>
                {preview.cases.map((item) => {
                  const impact = caseImpact.get(item.id);
                  const evidenceQuery = published && item.requested_at ? new URLSearchParams({
                    order_line_id: item.order_line_id,
                    requested_at: item.requested_at,
                    snapshot_id: published.snapshot_id,
                    evaluation_version: published.evaluation_version,
                  }) : null;
                  return (
                    <tr key={item.id}>
                      <th scope="row">
                        {evidenceQuery ? <Link to={`/returns?${evidenceQuery}`}>{item.id}</Link> : item.id}
                        <br /><code>{item.order_line_id}</code>
                        {item.requested_at && <time dateTime={item.requested_at}>{item.requested_at}</time>}
                      </th>
                      <td>
                        {impact?.before === null
                          ? (zh ? "现行版本没有可对比结果" : "No comparable current result")
                          : outcomeLabel(impact?.before?.status, zh)}
                        {impact?.before?.policy_id && <code>{impact.before.policy_id}</code>}
                        {impact?.before?.deadline_at && <time dateTime={impact.before.deadline_at}>{impact.before.deadline_at}</time>}
                      </td>
                      <td>
                        {outcomeLabel(item.actual_status, zh)}
                        {impact?.after?.policy_id && <code>{impact.after.policy_id}</code>}
                        {impact?.after?.deadline_at && <time dateTime={impact.after.deadline_at}>{impact.after.deadline_at}</time>}
                        {item.actual_reason_code && <code>{item.actual_reason_code}</code>}
                      </td>
                      <td>
                        {item.passed === true ? (zh ? "通过" : "Passed") : item.passed === false ? (zh ? "未通过" : "Failed") : "—"}
                        <span>{zh ? "预期 " : "Expected "}{outcomeLabel(item.expected_status, zh)}</span>
                        {item.expected_reason_code && <code>{item.expected_reason_code}</code>}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </section>
      )}
    </>
  );
}

function DraftReview({ draftId, zh }) {
  const [draft, setDraft] = useState(null);
  const [loadError, setLoadError] = useState("");
  const [attempt, setAttempt] = useState(0);
  const [confirming, setConfirming] = useState(false);
  const [publishing, setPublishing] = useState(false);
  const [publishError, setPublishError] = useState("");
  const draftPath = `${BUILD_API}/drafts/${encodeURIComponent(draftId)}`;
  const canPublish = draft?.status === "submitted" && draft.preview?.hash && !draft.preview?.issues?.length;
  const statuses = {
    draft: zh ? "草稿" : "Draft",
    submitted: zh ? "待发布" : "Ready for review",
    published: zh ? "已发布" : "Published",
  };

  useEffect(() => {
    const controller = new AbortController();
    api.get(draftPath, { signal: controller.signal }).then(({ data }) => {
      if (!controller.signal.aborted) setDraft(data);
    }).catch((err) => {
      if (!controller.signal.aborted) {
        setLoadError(errorMessage(err, zh ? "无法加载构建草稿。" : "The build draft could not be loaded."));
      }
    });
    return () => controller.abort();
  }, [draftPath, attempt, zh]);

  function refresh() {
    setLoadError("");
    setDraft(null);
    setAttempt((value) => value + 1);
  }

  async function publish(event) {
    event.preventDefault();
    if (!canPublish || publishing) return;
    const form = event.currentTarget;
    const token = new FormData(form).get("review-token").trim();
    form.reset();
    if (!token) return;
    setPublishing(true);
    setPublishError("");
    try {
      const { data } = await api.post(`${draftPath}/publish`, {
        revision: draft.revision,
        preview_hash: draft.preview.hash,
      }, { headers: { Authorization: `Bearer ${token}` } });
      setDraft(data);
      setConfirming(false);
    } catch (err) {
      setPublishError(errorMessage(err, zh ? "无法发布此版本。" : "This revision could not be published."));
    } finally {
      setPublishing(false);
    }
  }

  if (loadError) {
    return (
      <Alert type="error" showIcon title={loadError} action={<Button onClick={refresh}>{zh ? "重试" : "Try again"}</Button>} />
    );
  }
  if (!draft) return <Skeleton active title paragraph={{ rows: 3 }} />;

  return (
    <>
      <section className="rrb-section" aria-labelledby="rrb-draft">
        <div className="rrb-actions">
          <h2 id="rrb-draft">{zh ? "草稿审核" : "Review draft"}</h2>
          <Tag>{statuses[draft.status] ?? draft.status}</Tag>
          <Button className="rrb-refresh" icon={<ReloadOutlined aria-hidden="true" />} onClick={refresh}>
            {zh ? "刷新状态" : "Refresh status"}
          </Button>
        </div>
        <p>{draft.goal}</p>
        <code>{draft.id} · {zh ? "修订版" : "Revision"} {draft.revision}</code>
        {draft.status === "draft" && (
          <p>{zh ? "请让 Agent 完成预览并提交此修订版。" : "Ask the agent to validate and submit this revision."}</p>
        )}
        {draft.status === "published" && (
          <>
            <Alert type="success" showIcon title={zh ? "已发布退货本体" : "Returns ontology published"} />
            {draft.snapshot_id && <p><code>{draft.snapshot_id}</code></p>}
            <Link to="/returns">{zh ? "查看退货判定" : "View return decisions"}</Link>
          </>
        )}
      </section>
      {draft.preview && <Preview
        preview={draft.preview}
        published={draft.status === "published" && draft.snapshot_id && draft.evaluation_version ? draft : null}
        zh={zh}
      />}
      {canPublish && (
        <section className="rrb-section" aria-labelledby="rrb-publish">
          <h2 id="rrb-publish">{zh ? "发布此修订版" : "Publish this revision"}</h2>
          <p>{zh ? "此修订版将用于新的退货查询。已有历史证据链接仍指向原版本。" : "New return queries will use this revision. Existing evidence links keep their original versions."}</p>
          <Button type="primary" onClick={() => { setPublishError(""); setConfirming(true); }}>
            {zh ? "发布" : "Publish"}
          </Button>
        </section>
      )}
      <Modal
        title={zh ? `确认发布修订版 ${draft.revision}` : `Publish revision ${draft.revision}?`}
        open={confirming}
        destroyOnHidden
        closable={!publishing}
        keyboard={!publishing}
        mask={{ closable: !publishing }}
        onCancel={() => { if (!publishing) setConfirming(false); }}
        footer={null}
      >
        <form onSubmit={publish} className="rrb-publish-form">
          <label htmlFor="rrb-review-token">{zh ? "审核凭据" : "Review token"}</label>
          <Input.Password id="rrb-review-token" name="review-token" required autoComplete="off" />
          <p>{zh ? "请输入部署管理员提供的审核凭据。" : "Enter the review token provided by the deployment administrator."}</p>
          {publishError && <Alert type="error" showIcon title={publishError} />}
          <div className="rrb-actions">
            <Button disabled={publishing} onClick={() => setConfirming(false)}>{zh ? "取消" : "Cancel"}</Button>
            <Button type="primary" htmlType="submit" loading={publishing}>{zh ? "确认发布" : "Confirm publication"}</Button>
          </div>
        </form>
      </Modal>
    </>
  );
}

export default function RetailReturnsBuildPage() {
  const { i18n } = useTranslation();
  const zh = i18n.language.startsWith("zh");
  const [params] = useSearchParams();
  const draftId = params.get("draft");

  return (
    <section className="rr-page" aria-labelledby="rrb-title">
      <header className="rr-header">
        <Link className="rr-back" to="/returns">
          <ArrowLeftOutlined aria-hidden="true" /> {zh ? "返回退货判定" : "Back to return decisions"}
        </Link>
        <h1 id="rrb-title">{zh ? "构建退货本体" : "Build returns ontology"}</h1>
      </header>
      {draftId ? <DraftReview key={draftId} draftId={draftId} zh={zh} /> : <UploadSources zh={zh} />}
    </section>
  );
}
