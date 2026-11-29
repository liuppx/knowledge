"""add typed ontology assertions and immutable release snapshots

Revision ID: 20261129_ontology_assertions
Revises: 20261120_kdg_publication
Create Date: 2026-11-29 12:00:00
"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "20261129_ontology_assertions"
down_revision: Union[str, None] = "20261120_kdg_publication"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_unique_constraint(
        "uq_kb_releases_id_kb", "kb_releases", ["id", "kb_id"]
    )
    op.create_unique_constraint(
        "uq_ontology_objects_typed_scope",
        "ontology_objects",
        ["id", "kb_id", "owner_wallet_address", "object_type"],
    )

    op.create_table(
        "ontology_relation_types",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("kb_id", sa.Integer(), nullable=False),
        sa.Column("owner_wallet_address", sa.String(length=64), nullable=False),
        sa.Column("predicate_key", sa.String(length=128), nullable=False),
        sa.Column("label", sa.String(length=255), nullable=False),
        sa.Column("subject_type", sa.String(length=32), nullable=False),
        sa.Column("object_type", sa.String(length=32), nullable=False),
        sa.Column("created_by", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.CheckConstraint(
            "subject_type IN ('contract', 'product', 'organization')",
            name="ck_ontology_relation_types_subject_type",
        ),
        sa.CheckConstraint(
            "object_type IN ('contract', 'product', 'organization')",
            name="ck_ontology_relation_types_object_type",
        ),
        sa.ForeignKeyConstraint(["kb_id"], ["knowledge_bases.id"]),
        sa.ForeignKeyConstraint(
            ["kb_id", "owner_wallet_address"],
            ["knowledge_bases.id", "knowledge_bases.owner_wallet_address"],
            name="fk_ontology_relation_types_kb_owner",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "id", "kb_id", "owner_wallet_address", "subject_type", "object_type",
            name="uq_ontology_relation_types_typed_scope",
        ),
        sa.UniqueConstraint("kb_id", "predicate_key", name="uq_ontology_relation_types_kb_key"),
    )
    op.create_index("ix_ontology_relation_types_kb_id", "ontology_relation_types", ["kb_id"])
    op.create_index(
        "ix_ontology_relation_types_owner_wallet_address", "ontology_relation_types", ["owner_wallet_address"]
    )
    op.create_index(
        "ix_ontology_relation_types_kb_created", "ontology_relation_types", ["kb_id", "created_at"]
    )

    op.create_table(
        "ontology_assertions",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("kb_id", sa.Integer(), nullable=False),
        sa.Column("owner_wallet_address", sa.String(length=64), nullable=False),
        sa.Column("relation_type_id", sa.String(length=36), nullable=False),
        sa.Column("subject_id", sa.String(length=36), nullable=False),
        sa.Column("subject_type", sa.String(length=32), nullable=False),
        sa.Column("object_id", sa.String(length=36), nullable=False),
        sa.Column("object_type", sa.String(length=32), nullable=False),
        sa.Column("valid_from", sa.DateTime(), nullable=True),
        sa.Column("valid_to", sa.DateTime(), nullable=True),
        sa.Column("observed_at", sa.DateTime(), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("confidence", sa.Float(), nullable=False),
        sa.Column("evidence_id", sa.Integer(), nullable=False),
        sa.Column("created_by", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.CheckConstraint(
            "status IN ('candidate', 'accepted', 'rejected', 'disputed', 'retracted')",
            name="ck_ontology_assertions_status",
        ),
        sa.CheckConstraint("confidence >= 0 AND confidence <= 1", name="ck_ontology_assertions_confidence"),
        sa.CheckConstraint(
            "valid_to IS NULL OR valid_from IS NULL OR valid_to > valid_from",
            name="ck_ontology_assertions_valid_interval",
        ),
        sa.ForeignKeyConstraint(["kb_id"], ["knowledge_bases.id"]),
        sa.ForeignKeyConstraint(
            ["relation_type_id", "kb_id", "owner_wallet_address", "subject_type", "object_type"],
            [
                "ontology_relation_types.id",
                "ontology_relation_types.kb_id",
                "ontology_relation_types.owner_wallet_address",
                "ontology_relation_types.subject_type",
                "ontology_relation_types.object_type",
            ],
            name="fk_ontology_assertions_relation_scope_types",
        ),
        sa.ForeignKeyConstraint(
            ["subject_id", "kb_id", "owner_wallet_address", "subject_type"],
            [
                "ontology_objects.id",
                "ontology_objects.kb_id",
                "ontology_objects.owner_wallet_address",
                "ontology_objects.object_type",
            ],
            name="fk_ontology_assertions_subject_typed_scope",
        ),
        sa.ForeignKeyConstraint(
            ["object_id", "kb_id", "owner_wallet_address", "object_type"],
            [
                "ontology_objects.id",
                "ontology_objects.kb_id",
                "ontology_objects.owner_wallet_address",
                "ontology_objects.object_type",
            ],
            name="fk_ontology_assertions_object_typed_scope",
        ),
        sa.ForeignKeyConstraint(
            ["evidence_id", "kb_id", "owner_wallet_address"],
            [
                "ontology_evidence_references.id",
                "ontology_evidence_references.kb_id",
                "ontology_evidence_references.owner_wallet_address",
            ],
            name="fk_ontology_assertions_evidence_scope",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("id", "kb_id", "owner_wallet_address", name="uq_ontology_assertions_scope"),
    )
    op.create_index("ix_ontology_assertions_kb_id", "ontology_assertions", ["kb_id"])
    op.create_index("ix_ontology_assertions_owner_wallet_address", "ontology_assertions", ["owner_wallet_address"])
    op.create_index("ix_ontology_assertions_relation_type_id", "ontology_assertions", ["relation_type_id"])
    op.create_index("ix_ontology_assertions_evidence_id", "ontology_assertions", ["evidence_id"])
    op.create_index(
        "ix_ontology_assertions_kb_status_observed", "ontology_assertions", ["kb_id", "status", "observed_at"]
    )
    op.create_index(
        "ix_ontology_assertions_subject", "ontology_assertions", ["subject_id", "kb_id", "status"]
    )
    op.create_index(
        "ix_ontology_assertions_object", "ontology_assertions", ["object_id", "kb_id", "status"]
    )

    op.create_table(
        "ontology_assertion_reviews",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("assertion_id", sa.String(length=36), nullable=False),
        sa.Column("kb_id", sa.Integer(), nullable=False),
        sa.Column("owner_wallet_address", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("rationale", sa.Text(), nullable=False),
        sa.Column("evidence_id", sa.Integer(), nullable=False),
        sa.Column("reviewed_by", sa.String(length=64), nullable=False),
        sa.Column("reviewed_at", sa.DateTime(), nullable=False),
        sa.CheckConstraint(
            "status IN ('accepted', 'rejected', 'disputed', 'retracted')",
            name="ck_ontology_assertion_reviews_status",
        ),
        sa.ForeignKeyConstraint(["kb_id"], ["knowledge_bases.id"]),
        sa.ForeignKeyConstraint(
            ["assertion_id", "kb_id", "owner_wallet_address"],
            ["ontology_assertions.id", "ontology_assertions.kb_id", "ontology_assertions.owner_wallet_address"],
            name="fk_ontology_assertion_reviews_assertion_scope",
        ),
        sa.ForeignKeyConstraint(
            ["evidence_id", "kb_id", "owner_wallet_address"],
            [
                "ontology_evidence_references.id",
                "ontology_evidence_references.kb_id",
                "ontology_evidence_references.owner_wallet_address",
            ],
            name="fk_ontology_assertion_reviews_evidence_scope",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_ontology_assertion_reviews_kb_id", "ontology_assertion_reviews", ["kb_id"])
    op.create_index(
        "ix_ontology_assertion_reviews_owner_wallet_address", "ontology_assertion_reviews", ["owner_wallet_address"]
    )
    op.create_index(
        "ix_ontology_assertion_reviews_evidence_id", "ontology_assertion_reviews", ["evidence_id"]
    )
    op.create_index(
        "ix_ontology_assertion_reviews_assertion_reviewed",
        "ontology_assertion_reviews",
        ["assertion_id", "reviewed_at"],
    )

    op.create_table(
        "ontology_release_records",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("release_id", sa.Integer(), nullable=False),
        sa.Column("kb_id", sa.Integer(), nullable=False),
        sa.Column("record_type", sa.String(length=32), nullable=False),
        sa.Column("record_id", sa.String(length=36), nullable=False),
        sa.Column("relation_key", sa.String(length=128), nullable=True),
        sa.Column("subject_id", sa.String(length=36), nullable=True),
        sa.Column("subject_type", sa.String(length=32), nullable=True),
        sa.Column("object_id", sa.String(length=36), nullable=True),
        sa.Column("object_type", sa.String(length=32), nullable=True),
        sa.Column("valid_from", sa.DateTime(), nullable=True),
        sa.Column("valid_to", sa.DateTime(), nullable=True),
        sa.Column("snapshot_json", sa.JSON(), nullable=False),
        sa.Column("content_hash", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.CheckConstraint(
            "record_type IN ('object', 'relation_type', 'assertion')",
            name="ck_ontology_release_record_type",
        ),
        sa.ForeignKeyConstraint(["kb_id"], ["knowledge_bases.id"]),
        sa.ForeignKeyConstraint(
            ["release_id", "kb_id"],
            ["kb_releases.id", "kb_releases.kb_id"],
            name="fk_ontology_release_record_release_kb",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("release_id", "record_type", "record_id", name="uq_ontology_release_record"),
    )
    op.create_index("ix_ontology_release_records_kb_id", "ontology_release_records", ["kb_id"])
    op.create_index(
        "ix_ontology_release_records_relation", "ontology_release_records", ["release_id", "relation_key"]
    )
    op.create_index(
        "ix_ontology_release_records_subject", "ontology_release_records", ["release_id", "subject_id"]
    )
    op.create_index(
        "ix_ontology_release_records_object", "ontology_release_records", ["release_id", "object_id"]
    )


def downgrade() -> None:
    op.drop_table("ontology_release_records")
    op.drop_table("ontology_assertion_reviews")
    op.drop_table("ontology_assertions")
    op.drop_table("ontology_relation_types")
    op.drop_constraint("uq_ontology_objects_typed_scope", "ontology_objects", type_="unique")
    op.drop_constraint("uq_kb_releases_id_kb", "kb_releases", type_="unique")
