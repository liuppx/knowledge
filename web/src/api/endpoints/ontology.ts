import { request } from "../client";
import type { Schema } from "../types";

export type OntologyEvidence = Schema<"OntologyEvidenceRead">;
export type OntologyEvidenceCreate = Schema<"OntologyEvidenceCreate">;
export type OntologyObject = Schema<"OntologyObjectRead">;
export type OntologyObjectCreate = Schema<"OntologyObjectCreate">;
export type OntologyRelationType = Schema<"OntologyRelationTypeRead">;
export type OntologyRelationTypeCreate = Schema<"OntologyRelationTypeCreate">;
export type OntologyAssertion = Schema<"OntologyAssertionRead">;
export type OntologyAssertionCreate = Schema<"OntologyAssertionCreate">;
export type OntologyConflict = Schema<"OntologyConflictRead">;
export type OntologyReviewCreate = Schema<"OntologyReviewCreate">;
export type OntologyCrosswalkCreate = Schema<"OntologyCrosswalkCreate">;
export type OntologyAssertionReviewCreate = Schema<"OntologyAssertionReviewCreate">;
export type OntologyConflictAdjudicate = Schema<"OntologyConflictAdjudicate">;
export type OntologyReleaseSnapshot = Schema<"OntologyReleaseSnapshotRead">;

const base = (kbId: number) => `/api/v2/public/knowledge/${kbId}/ontology`;

export const ontologyApi = {
  evidence: {
    list: (kbId: number) => request<OntologyEvidence[]>(`${base(kbId)}/evidence`),
    create: (kbId: number, payload: OntologyEvidenceCreate) =>
      request<OntologyEvidence>(`${base(kbId)}/evidence`, { method: "POST", json: payload }),
  },
  objects: {
    list: (kbId: number) => request<OntologyObject[]>(`${base(kbId)}/objects`),
    create: (kbId: number, payload: OntologyObjectCreate) =>
      request<OntologyObject>(`${base(kbId)}/objects`, { method: "POST", json: payload }),
    registerIdentifier: (kbId: number, objectId: string, payload: Schema<"OntologyIdentifierCreate">) =>
      request(`${base(kbId)}/objects/${objectId}/identifiers`, { method: "POST", json: payload }),
    confirmCrosswalk: (kbId: number, objectId: string, payload: OntologyCrosswalkCreate) =>
      request(`${base(kbId)}/objects/${objectId}/crosswalks`, { method: "POST", json: payload }),
    review: (kbId: number, objectId: string, payload: OntologyReviewCreate) =>
      request(`${base(kbId)}/objects/${objectId}/reviews`, { method: "POST", json: payload }),
    reportConflict: (kbId: number, claimantId: string, payload: Schema<"OntologyConflictReportCreate">) =>
      request<OntologyConflict>(`${base(kbId)}/objects/${claimantId}/conflicts`, { method: "POST", json: payload }),
  },
  relations: {
    list: (kbId: number) => request<OntologyRelationType[]>(`${base(kbId)}/relations`),
    create: (kbId: number, payload: OntologyRelationTypeCreate) =>
      request<OntologyRelationType>(`${base(kbId)}/relations`, { method: "POST", json: payload }),
  },
  assertions: {
    list: (kbId: number) => request<OntologyAssertion[]>(`${base(kbId)}/assertions`),
    create: (kbId: number, relationId: string, payload: OntologyAssertionCreate) =>
      request<OntologyAssertion>(`${base(kbId)}/relations/${relationId}/assertions`, { method: "POST", json: payload }),
    review: (kbId: number, assertionId: string, payload: OntologyAssertionReviewCreate) =>
      request<OntologyAssertion>(`${base(kbId)}/assertions/${assertionId}/reviews`, { method: "POST", json: payload }),
  },
  conflicts: {
    list: (kbId: number) => request<OntologyConflict[]>(`${base(kbId)}/conflicts`),
    adjudicate: (kbId: number, conflictId: string, payload: OntologyConflictAdjudicate) =>
      request<OntologyConflict>(`${base(kbId)}/conflicts/${conflictId}/adjudications`, { method: "POST", json: payload }),
  },
  releaseSnapshot: (kbId: number, releaseId: number) =>
    request<OntologyReleaseSnapshot>(`${base(kbId)}/releases/${releaseId}`),
};
