import { useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";

import { messageFor } from "../../api/client";
import {
  ontologyApi,
  type OntologyAssertion,
  type OntologyConflict,
  type OntologyEvidence,
  type OntologyObject,
  type OntologyRelationType,
} from "../../api/endpoints/ontology";
import { kbKeys } from "../../api/queries/kbs";
import { useKbId } from "../../app/kbRoute";
import { Badge } from "../../ui/Badge";
import { EmptyState, ErrorState, LoadingState } from "../../ui/states";
import { useToast } from "../../ui/Toast";

const TABS = [
  { key: "objects", label: "对象" },
  { key: "relations", label: "关系类型" },
  { key: "assertions", label: "断言审核" },
  { key: "evidence", label: "Evidence" },
  { key: "conflicts", label: "身份冲突" },
] as const;
type Tab = (typeof TABS)[number]["key"];
type ObjectType = OntologyObject["object_type"];
type AssertionDecision = "accepted" | "rejected" | "disputed" | "retracted";

const OBJECT_TYPES: { value: ObjectType; label: string }[] = [
  { value: "contract", label: "合同" },
  { value: "product", label: "产品" },
  { value: "organization", label: "组织" },
];

function field(form: HTMLFormElement, name: string): string {
  return String(new FormData(form).get(name) ?? "").trim();
}

function nullableDate(value: string): string | null {
  return value ? new Date(value).toISOString() : null;
}

function displayDate(value: string | null | undefined): string {
  return value ? new Date(value).toLocaleString() : "无期限";
}

function useOntologyData(kbId: number) {
  const prefix = ["kbs", kbId, "ontology"] as const;
  const evidence = useQuery({ queryKey: [...prefix, "evidence"], queryFn: () => ontologyApi.evidence.list(kbId) });
  const objects = useQuery({ queryKey: [...prefix, "objects"], queryFn: () => ontologyApi.objects.list(kbId) });
  const relations = useQuery({ queryKey: [...prefix, "relations"], queryFn: () => ontologyApi.relations.list(kbId) });
  const assertions = useQuery({ queryKey: [...prefix, "assertions"], queryFn: () => ontologyApi.assertions.list(kbId) });
  const conflicts = useQuery({ queryKey: [...prefix, "conflicts"], queryFn: () => ontologyApi.conflicts.list(kbId) });
  return { evidence, objects, relations, assertions, conflicts, prefix };
}

export function OntologyPage() {
  const kbId = useKbId();
  const queryClient = useQueryClient();
  const toast = useToast();
  const data = useOntologyData(kbId);
  const [tab, setTab] = useState<Tab>("objects");
  const [selectedObjectId, setSelectedObjectId] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const objects = data.objects.data ?? [];
  const evidence = data.evidence.data ?? [];
  const relations = data.relations.data ?? [];
  const assertions = data.assertions.data ?? [];
  const conflicts = data.conflicts.data ?? [];
  const selectedObject = objects.find((item) => item.id === selectedObjectId) ?? null;

  async function perform(action: () => Promise<unknown>, successMessage: string, form?: HTMLFormElement) {
    setSaving(true);
    try {
      await action();
      await queryClient.invalidateQueries({ queryKey: data.prefix });
      void queryClient.invalidateQueries({ queryKey: kbKeys.workbench(kbId) });
      form?.reset();
      toast.success(successMessage);
    } catch (cause) {
      toast.error(messageFor(cause, "本体数据保存失败"));
    } finally {
      setSaving(false);
    }
  }

  const queryError = [data.evidence.error, data.objects.error, data.relations.error, data.assertions.error, data.conflicts.error].find(Boolean);
  const isLoading = [data.evidence, data.objects, data.relations, data.assertions, data.conflicts].some((query) => query.isLoading);

  return (
    <>
      <header className="page-header ontology-header">
        <div>
          <p className="eyebrow">Knowledge 本体</p>
          <h1>本体治理</h1>
          <p className="muted">用 Evidence 确认业务对象，再维护有方向和有效期的关系事实。</p>
        </div>
        <Link className="outline-button ontology-release-link" to={`/knowledge/${kbId}/release`}>
          查看发布版本
        </Link>
      </header>

      <div className="ontology-flow" aria-label="本体治理流程">
        <span><b>Evidence</b> 来源依据</span>
        <span><b>对象身份</b> 稳定标识</span>
        <span><b>关系断言</b> 类型与时态</span>
        <span><b>Release</b> 授权读取</span>
      </div>

      <nav className="tabs" aria-label="本体治理">
        {TABS.map((item) => (
          <button
            key={item.key}
            type="button"
            className={`tab${tab === item.key ? " active" : ""}`}
            aria-current={tab === item.key ? "page" : undefined}
            onClick={() => setTab(item.key)}
          >
            {item.label}
            {item.key === "assertions" ? <span className="ontology-tab-count">{assertions.filter((entry) => entry.status === "candidate").length}</span> : null}
            {item.key === "conflicts" ? <span className="ontology-tab-count">{conflicts.filter((entry) => entry.status === "open").length}</span> : null}
          </button>
        ))}
      </nav>

      {queryError ? <ErrorState error={queryError} fallback="本体数据加载失败" onRetry={() => void queryClient.invalidateQueries({ queryKey: data.prefix })} /> : null}
      {isLoading ? <LoadingState label="正在读取本体数据…" /> : null}

      {!queryError && !isLoading && tab === "objects" ? (
        <ObjectsPanel
          kbId={kbId}
          objects={objects}
          evidence={evidence}
          selectedObject={selectedObject}
          selectedObjectId={selectedObjectId}
          setSelectedObjectId={setSelectedObjectId}
          saving={saving}
          perform={perform}
        />
      ) : null}
      {!queryError && !isLoading && tab === "relations" ? (
        <RelationsPanel kbId={kbId} relations={relations} saving={saving} perform={perform} />
      ) : null}
      {!queryError && !isLoading && tab === "assertions" ? (
        <AssertionsPanel kbId={kbId} assertions={assertions} objects={objects} relations={relations} evidence={evidence} saving={saving} perform={perform} />
      ) : null}
      {!queryError && !isLoading && tab === "evidence" ? (
        <EvidencePanel kbId={kbId} evidence={evidence} saving={saving} perform={perform} />
      ) : null}
      {!queryError && !isLoading && tab === "conflicts" ? (
        <ConflictsPanel kbId={kbId} conflicts={conflicts} evidence={evidence} saving={saving} perform={perform} />
      ) : null}
    </>
  );
}

type Perform = (action: () => Promise<unknown>, successMessage: string, form?: HTMLFormElement) => Promise<void>;

function EvidenceOptions({ evidence }: { evidence: OntologyEvidence[] }) {
  return (
    <select name="evidence_id" aria-label="Evidence" required defaultValue="">
      <option value="" disabled>选择 Evidence</option>
      {evidence.map((item) => <option key={item.id} value={item.id}>#{item.id} · {item.uri}</option>)}
    </select>
  );
}

function ObjectsPanel({
  kbId,
  objects,
  evidence,
  selectedObject,
  selectedObjectId,
  setSelectedObjectId,
  saving,
  perform,
}: {
  kbId: number;
  objects: OntologyObject[];
  evidence: OntologyEvidence[];
  selectedObject: OntologyObject | null;
  selectedObjectId: string | null;
  setSelectedObjectId: (id: string | null) => void;
  saving: boolean;
  perform: Perform;
}) {
  return (
    <div className="ontology-workspace">
      <section className="panel ontology-form-panel">
        <div className="panel-heading"><h2>新建对象</h2><Badge status="candidate" /></div>
        {evidence.length === 0 ? <p className="muted">先在 Evidence 页登记来源，再创建对象。</p> : (
          <form className="form-grid" onSubmit={(event: FormEvent<HTMLFormElement>) => {
            event.preventDefault();
            const form = event.currentTarget;
            void perform(() => ontologyApi.objects.create(kbId, {
              object_type: field(form, "object_type") as ObjectType,
              label: field(form, "label"),
              evidence_id: Number(field(form, "evidence_id")),
            }), "对象已创建", form);
          }}>
            <label className="field"><span>类型</span><select name="object_type" defaultValue="contract">{OBJECT_TYPES.map((type) => <option key={type.value} value={type.value}>{type.label}</option>)}</select></label>
            <label className="field"><span>名称</span><input name="label" required maxLength={512} /></label>
            <label className="field"><span>创建依据</span><EvidenceOptions evidence={evidence} /></label>
            <button className="primary-button" type="submit" disabled={saving}>创建对象</button>
          </form>
        )}
      </section>

      <section className="panel ontology-list-panel">
        <div className="panel-heading"><h2>对象身份</h2><span className="muted">{objects.length} 个对象</span></div>
        {objects.length === 0 ? <EmptyState title="还没有本体对象" description="创建合同、产品或组织对象，并为它们登记稳定标识。" /> : (
          <div className="ontology-object-list">
            {objects.map((item) => (
              <button key={item.id} type="button" className={`ontology-object-row${selectedObjectId === item.id ? " selected" : ""}`} onClick={() => setSelectedObjectId(selectedObjectId === item.id ? null : item.id)}>
                <span className="ontology-object-name"><strong>{item.label}</strong><small>{OBJECT_TYPES.find((type) => type.value === item.object_type)?.label} · {(item.identifiers ?? []).length} 个外部标识</small></span>
                <Badge status={item.identity_status} />
              </button>
            ))}
          </div>
        )}
      </section>

      {selectedObject ? <ObjectIdentityPanel kbId={kbId} object={selectedObject} objects={objects} evidence={evidence} saving={saving} perform={perform} /> : null}
    </div>
  );
}

function ObjectIdentityPanel({
  kbId,
  object,
  objects,
  evidence,
  saving,
  perform,
}: {
  kbId: number;
  object: OntologyObject;
  objects: OntologyObject[];
  evidence: OntologyEvidence[];
  saving: boolean;
  perform: Perform;
}) {
  const otherIdentifiers = objects
    .filter((item) => item.id !== object.id)
    .flatMap((item) => (item.identifiers ?? []).map((identifier) => ({ ...identifier, objectLabel: item.label })));
  const identifiers = object.identifiers ?? [];
  const crosswalks = object.crosswalks ?? [];
  return (
    <section className="panel ontology-detail-panel">
      <div className="panel-heading"><div><h2>{object.label}</h2><p className="muted mono">{object.id}</p></div><Badge status={object.identity_status} /></div>
      <div className="ontology-detail-grid">
        <div>
          <h3>登记外部标识</h3>
          <form className="form-grid" onSubmit={(event: FormEvent<HTMLFormElement>) => {
            event.preventDefault();
            const form = event.currentTarget;
            void perform(() => ontologyApi.objects.registerIdentifier(kbId, object.id, {
              namespace: field(form, "namespace"),
              value: field(form, "value"),
              evidence_id: Number(field(form, "evidence_id")),
            }), "外部标识已登记", form);
          }}>
            <label className="field"><span>标识命名空间</span><input name="namespace" required placeholder="registry:company" /></label>
            <label className="field"><span>标识值</span><input name="value" required /></label>
            <EvidenceOptions evidence={evidence} />
            <button type="submit" disabled={saving || evidence.length === 0}>登记标识</button>
          </form>
          {identifiers.length ? <ul className="ontology-identifier-list">{identifiers.map((item) => <li key={item.id}><code>{item.namespace}:{item.value}</code><small>Evidence #{item.evidence_id}</small></li>)}</ul> : <p className="muted">尚无外部标识。</p>}
        </div>
        <div>
          <h3>确认权威对照</h3>
          {identifiers.length === 0 ? <p className="muted">登记一个外部标识后，才能通过权威对照确认身份。</p> : (
            <form className="form-grid" onSubmit={(event: FormEvent<HTMLFormElement>) => {
              event.preventDefault();
              const form = event.currentTarget;
              const chosen = identifiers.find((item) => String(item.id) === field(form, "identifier_id"));
              if (!chosen) return;
              void perform(() => ontologyApi.objects.confirmCrosswalk(kbId, object.id, {
                namespace: chosen.namespace,
                source_value: chosen.value,
                authority: field(form, "authority"),
                canonical_namespace: field(form, "canonical_namespace"),
                canonical_value: field(form, "canonical_value"),
                evidence_id: Number(field(form, "evidence_id")),
              }), "权威对照已确认对象身份", form);
            }}>
              <label className="field"><span>来源标识</span><select name="identifier_id" defaultValue="">{identifiers.map((item) => <option key={item.id} value={item.id}>{item.namespace}:{item.value}</option>)}</select></label>
              <label className="field"><span>权威机构</span><input name="authority" required placeholder="官方登记机构" /></label>
              <label className="field"><span>规范命名空间</span><input name="canonical_namespace" required /></label>
              <label className="field"><span>规范标识</span><input name="canonical_value" required /></label>
              <EvidenceOptions evidence={evidence} />
              <button type="submit" disabled={saving || evidence.length === 0}>确认身份</button>
            </form>
          )}
          {crosswalks.map((item) => <p key={item.id} className="ontology-crosswalk">{item.authority} · {item.canonical_namespace}:{item.canonical_value}</p>)}
        </div>
      </div>

      <details className="ontology-secondary-action">
        <summary>提交身份评审或报告标识冲突</summary>
        <div className="ontology-detail-grid">
          <form className="form-grid" onSubmit={(event: FormEvent<HTMLFormElement>) => {
            event.preventDefault();
            const form = event.currentTarget;
            void perform(() => ontologyApi.objects.review(kbId, object.id, {
              status: field(form, "status") as "candidate" | "ambiguous" | "insufficient_evidence",
              rationale: field(form, "rationale"),
              evidence_id: Number(field(form, "evidence_id")),
            }), "身份评审已记录", form);
          }}>
            <h3>身份状态评审</h3>
            <label className="field"><span>评审状态</span><select name="status"><option value="candidate">候选</option><option value="ambiguous">身份不明确</option><option value="insufficient_evidence">证据不足</option></select></label>
            <label className="field"><span>理由</span><textarea name="rationale" required rows={2} /></label>
            <EvidenceOptions evidence={evidence} />
            <button type="submit" disabled={saving || evidence.length === 0}>记录评审</button>
          </form>
          <form className="form-grid" onSubmit={(event: FormEvent<HTMLFormElement>) => {
            event.preventDefault();
            const form = event.currentTarget;
            void perform(() => ontologyApi.objects.reportConflict(kbId, object.id, {
              namespace: field(form, "namespace"),
              value: field(form, "value"),
              evidence_id: Number(field(form, "evidence_id")),
            }), "标识冲突已报告", form);
          }}>
            <h3>报告标识冲突</h3>
            {otherIdentifiers.length === 0 ? <p className="muted">其他对象尚未登记外部标识。</p> : (
              <>
                <label className="field"><span>冲突标识</span><select name="identifier_id" defaultValue="" onChange={(event) => {
                  const identifier = otherIdentifiers.find((item) => String(item.id) === event.target.value);
                  const form = event.currentTarget.form;
                  if (!identifier || !form) return;
                  (form.elements.namedItem("namespace") as HTMLInputElement).value = identifier.namespace;
                  (form.elements.namedItem("value") as HTMLInputElement).value = identifier.value;
                }}><option value="" disabled>选择其他对象的标识</option>{otherIdentifiers.map((item) => <option key={item.id} value={item.id}>{item.objectLabel} · {item.namespace}:{item.value}</option>)}</select></label>
                <input type="hidden" name="namespace" />
                <input type="hidden" name="value" />
                <EvidenceOptions evidence={evidence} />
                <button type="submit" disabled={saving || evidence.length === 0}>报告冲突</button>
              </>
            )}
          </form>
        </div>
      </details>
    </section>
  );
}

function RelationsPanel({ kbId, relations, saving, perform }: { kbId: number; relations: OntologyRelationType[]; saving: boolean; perform: Perform }) {
  return (
    <div className="ontology-workspace ontology-relations-layout">
      <section className="panel ontology-form-panel">
        <div className="panel-heading"><h2>定义关系类型</h2></div>
        <form className="form-grid" onSubmit={(event: FormEvent<HTMLFormElement>) => {
          event.preventDefault();
          const form = event.currentTarget;
          void perform(() => ontologyApi.relations.create(kbId, {
            predicate_key: field(form, "predicate_key"),
            label: field(form, "label"),
            subject_type: field(form, "subject_type") as ObjectType,
            object_type: field(form, "object_type") as ObjectType,
          }), "关系类型已创建", form);
        }}>
          <label className="field"><span>关系键</span><input name="predicate_key" pattern="[a-z][a-z0-9_]*" required placeholder="applies_to" /></label>
          <label className="field"><span>显示名称</span><input name="label" required placeholder="适用于" /></label>
          <div className="form-row ontology-type-pair">
            <label className="field"><span>起点类型</span><select name="subject_type">{OBJECT_TYPES.map((type) => <option key={type.value} value={type.value}>{type.label}</option>)}</select></label>
            <span aria-hidden="true" className="ontology-arrow">→</span>
            <label className="field"><span>终点类型</span><select name="object_type">{OBJECT_TYPES.map((type) => <option key={type.value} value={type.value}>{type.label}</option>)}</select></label>
          </div>
          <button className="primary-button" type="submit" disabled={saving}>创建关系类型</button>
        </form>
      </section>
      <section className="panel ontology-list-panel">
        <div className="panel-heading"><h2>关系词汇</h2><span className="muted">{relations.length} 种</span></div>
        {relations.length === 0 ? <EmptyState title="还没有关系类型" description="定义关系名称和两端对象类型，后续断言将受此类型约束。" /> : (
          <div className="ontology-relation-list">{relations.map((item) => (
            <article className="ontology-relation-row" key={item.id}>
              <div><strong>{item.label}</strong><small className="mono">{item.predicate_key}</small></div>
              <div className="ontology-relation-path"><Badge status={item.subject_type}>{OBJECT_TYPES.find((type) => type.value === item.subject_type)?.label}</Badge><span aria-hidden="true">→</span><Badge status={item.object_type}>{OBJECT_TYPES.find((type) => type.value === item.object_type)?.label}</Badge></div>
            </article>
          ))}</div>
        )}
      </section>
    </div>
  );
}

function AssertionsPanel({
  kbId,
  assertions,
  objects,
  relations,
  evidence,
  saving,
  perform,
}: {
  kbId: number;
  assertions: OntologyAssertion[];
  objects: OntologyObject[];
  relations: OntologyRelationType[];
  evidence: OntologyEvidence[];
  saving: boolean;
  perform: Perform;
}) {
  const [relationId, setRelationId] = useState("");
  const selectedRelation = relations.find((item) => item.id === (relationId || relations[0]?.id)) ?? null;
  const [decisions, setDecisions] = useState<Record<string, AssertionDecision>>({});
  const availableDecisions = (status: string): AssertionDecision[] => {
    if (status === "candidate") return ["accepted", "rejected", "disputed"];
    if (status === "accepted") return ["disputed", "retracted"];
    if (status === "disputed") return ["accepted", "rejected", "retracted"];
    return [];
  };
  return (
    <div className="ontology-workspace ontology-assertions-layout">
      <section className="panel ontology-form-panel">
        <div className="panel-heading"><h2>记录关系事实</h2><Badge status="candidate" /></div>
        {relations.length === 0 ? <p className="muted">先定义关系类型。</p> : evidence.length === 0 ? <p className="muted">先登记 Evidence。</p> : (
          <form className="form-grid" onSubmit={(event: FormEvent<HTMLFormElement>) => {
            event.preventDefault();
            const form = event.currentTarget;
            const activeRelation = relations.find((item) => item.id === field(form, "relation_type_id"));
            if (!activeRelation) return;
            void perform(() => ontologyApi.assertions.create(kbId, activeRelation.id, {
              subject_id: field(form, "subject_id"),
              object_id: field(form, "object_id"),
              valid_from: nullableDate(field(form, "valid_from")),
              valid_to: nullableDate(field(form, "valid_to")),
              observed_at: null,
              confidence: Number(field(form, "confidence")),
              evidence_id: Number(field(form, "evidence_id")),
            }), "断言已提交审核", form);
          }}>
            <label className="field"><span>关系类型</span><select name="relation_type_id" value={selectedRelation?.id ?? ""} onChange={(event) => setRelationId(event.target.value)}>{relations.map((item) => <option key={item.id} value={item.id}>{item.label} · {item.predicate_key}</option>)}</select></label>
            <label className="field"><span>起点对象</span><select name="subject_id" required defaultValue="">{objects.filter((item) => item.object_type === selectedRelation?.subject_type).map((item) => <option key={item.id} value={item.id}>{item.label} · {item.identity_status}</option>)}</select></label>
            <label className="field"><span>终点对象</span><select name="object_id" required defaultValue="">{objects.filter((item) => item.object_type === selectedRelation?.object_type).map((item) => <option key={item.id} value={item.id}>{item.label} · {item.identity_status}</option>)}</select></label>
            <label className="field"><span>有效开始</span><input name="valid_from" type="datetime-local" /></label>
            <label className="field"><span>有效结束</span><input name="valid_to" type="datetime-local" /></label>
            <label className="field"><span>置信度</span><input name="confidence" type="number" min="0" max="1" step="0.01" defaultValue="1" /></label>
            <label className="field"><span>Evidence</span><EvidenceOptions evidence={evidence} /></label>
            <button className="primary-button" type="submit" disabled={saving || !selectedRelation || evidence.length === 0}>提交断言</button>
          </form>
        )}
      </section>

      <section className="panel ontology-list-panel">
        <div className="panel-heading"><h2>断言与审核记录</h2><span className="muted">{assertions.length} 条</span></div>
        {assertions.length === 0 ? <EmptyState title="还没有断言" description="关系事实会先进入候选状态，审核通过后才能进入 Release。" /> : (
          <div className="ontology-assertion-list">{assertions.map((item) => {
            const decisionsForRow = availableDecisions(item.status);
            const currentDecision = decisions[item.id] ?? decisionsForRow[0];
            return (
              <article className="ontology-assertion-row" key={item.id}>
                <div className="ontology-assertion-path">
                  <div><small>{item.subject_type}</small><strong>{item.subject_label}</strong></div>
                  <span className="ontology-assertion-edge"><small>{item.predicate_key}</small>→</span>
                  <div><small>{item.object_type}</small><strong>{item.object_label}</strong></div>
                  <Badge status={item.status} />
                </div>
                <p className="ontology-assertion-meta">{displayDate(item.valid_from)} – {displayDate(item.valid_to)} · 置信度 {item.confidence.toFixed(2)} · Evidence #{item.evidence.id}</p>
                <a className="text-link ontology-evidence-link" href={item.evidence.uri} target="_blank" rel="noreferrer">{item.evidence.uri}</a>
                {(item.reviews ?? []).length ? <ul className="ontology-review-history">{(item.reviews ?? []).map((review) => <li key={review.id}><Badge status={review.status} />{review.rationale}<small>{review.reviewed_by} · {displayDate(review.reviewed_at)}</small></li>)}</ul> : null}
                {decisionsForRow.length ? (
                  <form className="ontology-review-form" onSubmit={(event: FormEvent<HTMLFormElement>) => {
                    event.preventDefault();
                    const form = event.currentTarget;
                    void perform(() => ontologyApi.assertions.review(kbId, item.id, {
                      status: field(form, "status") as AssertionDecision,
                      rationale: field(form, "rationale"),
                      evidence_id: Number(field(form, "evidence_id")),
                    }), "断言审核已记录", form);
                  }}>
                    <label className="field"><span>审核决定</span><select name="status" value={currentDecision} onChange={(event) => setDecisions((current) => ({ ...current, [item.id]: event.target.value as AssertionDecision }))}>{decisionsForRow.map((value) => <option key={value} value={value}>{value === "accepted" ? "接受" : value === "rejected" ? "驳回" : value === "disputed" ? "标记争议" : "撤回"}</option>)}</select></label>
                    <label className="field"><span>理由</span><input name="rationale" required /></label>
                    <EvidenceOptions evidence={evidence} />
                    <button type="submit" disabled={saving || evidence.length === 0}>保存审核</button>
                  </form>
                ) : null}
              </article>
            );
          })}</div>
        )}
      </section>
    </div>
  );
}

function EvidencePanel({ kbId, evidence, saving, perform }: { kbId: number; evidence: OntologyEvidence[]; saving: boolean; perform: Perform }) {
  return (
    <div className="ontology-workspace ontology-evidence-layout">
      <section className="panel ontology-form-panel">
        <div className="panel-heading"><h2>登记 Evidence 引用</h2></div>
        <form className="form-grid" onSubmit={(event: FormEvent<HTMLFormElement>) => {
          event.preventDefault();
          const form = event.currentTarget;
          void perform(() => ontologyApi.evidence.create(kbId, {
            uri: field(form, "uri"),
            source_version: field(form, "source_version"),
            locator: field(form, "locator"),
            checksum: field(form, "checksum"),
          }), "Evidence 引用已登记", form);
        }}>
          <label className="field"><span>来源 URI</span><input name="uri" type="url" required placeholder="https://… 或 Warehouse 路径" /></label>
          <label className="field"><span>来源版本</span><input name="source_version" required placeholder="文档版本、提交哈希或发布日期" /></label>
          <label className="field"><span>定位信息</span><textarea name="locator" rows={2} /></label>
          <label className="field"><span>校验值</span><input name="checksum" placeholder="sha256:…" /></label>
          <button className="primary-button" type="submit" disabled={saving}>登记 Evidence</button>
        </form>
      </section>
      <section className="panel ontology-list-panel">
        <div className="panel-heading"><h2>来源依据</h2><span className="muted">{evidence.length} 条</span></div>
        {evidence.length === 0 ? <EmptyState title="还没有 Evidence 引用" description="为对象和关系事实添加可回溯的来源 URI、版本与定位。" /> : (
          <div className="ontology-evidence-list">{evidence.map((item) => <article className="ontology-evidence-row" key={item.id}>
            <div><strong>Evidence #{item.id}</strong><span className="mono">{item.source_version}</span></div>
            <a className="text-link" href={item.uri} target="_blank" rel="noreferrer">{item.uri}</a>
            {item.locator ? <p>{item.locator}</p> : null}
            {item.checksum ? <small className="mono">{item.checksum}</small> : null}
          </article>)}</div>
        )}
      </section>
    </div>
  );
}

function ConflictsPanel({ kbId, conflicts, evidence, saving, perform }: { kbId: number; conflicts: OntologyConflict[]; evidence: OntologyEvidence[]; saving: boolean; perform: Perform }) {
  return (
    <section className="panel ontology-list-panel">
      <div className="panel-heading"><h2>对象标识冲突</h2><span className="muted">{conflicts.filter((item) => item.status === "open").length} 个待裁决</span></div>
      {conflicts.length === 0 ? <EmptyState title="没有标识冲突" description="发现同一外部标识被多个对象认领时，会保留双方并在这里裁决。" /> : (
        <div className="ontology-conflict-list">{conflicts.map((item) => (
          <article className="ontology-conflict-row" key={item.id}>
            <div className="panel-heading"><div><strong>{item.namespace}:{item.value}</strong><p className="muted">报告 {(item.reports ?? []).length} 次 · {displayDate(item.reported_at)}</p></div><Badge status={item.status} /></div>
            <div className="ontology-conflict-objects"><span className="mono">{item.existing_object_id}</span><span aria-hidden="true">↔</span><span className="mono">{item.claimant_object_id}</span></div>
            {item.resolution ? <p>{item.resolution.rationale}</p> : null}
            {item.status === "open" ? <details className="ontology-secondary-action"><summary>裁决为驳回竞争认领</summary>
              <form className="ontology-review-form" onSubmit={(event: FormEvent<HTMLFormElement>) => {
                event.preventDefault();
                const form = event.currentTarget;
                void perform(() => ontologyApi.conflicts.adjudicate(kbId, item.id, {
                  decision: "claim_rejected",
                  rationale: field(form, "rationale"),
                  evidence_id: Number(field(form, "evidence_id")),
                }), "冲突裁决已记录", form);
              }}>
                <label className="field"><span>裁决理由</span><input name="rationale" required /></label>
                <EvidenceOptions evidence={evidence} />
                <button type="submit" disabled={saving || evidence.length === 0}>记录裁决</button>
              </form>
            </details> : null}
          </article>
        ))}</div>
      )}
    </section>
  );
}
