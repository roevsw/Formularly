//! Semantic normalisation, diff and three-way merge for Formularly ASTs.
//!
//! The module works on the JSON equation AST used by the Formularly editor.
//! Main entry points:
//!
//! * [`canonical::normalize_ast`] / [`canonical::validate_ast`] /
//!   [`canonical::canonical_hash`] — canonical tree, structural validation and
//!   content hashing.
//! * [`semantic::semantic_form`] / [`semantic::semantic_hash`] /
//!   [`semantic::semantically_equal`] — presentation-independent comparison.
//! * [`diff::diff_ast`] / [`diff::changed_paths`] — structural diff with
//!   JSON-pointer paths.
//! * [`merge::merge3`] / [`merge::merge_equation_records`] — three-way merge
//!   with conflict reporting and revision lineage.
//! * [`reconcile::compare_for_reconcile`] / [`reconcile::reconcile_merge`] —
//!   helpers for the document reconcile workflow.

pub mod canonical;
pub mod diff;
pub mod diffseq;
pub mod merge;
pub mod reconcile;
pub mod semantic;

pub use canonical::{
    canonical_hash, canonical_json, char_node, classify_role, create_math, iter_nodes,
    json_pointer, normalize_ast, normalize_node, pointer_parts, space_node, text_node,
    validate_ast, AST_VERSION, ROLES,
};
pub use diff::{changed_paths, diff_ast};
pub use merge::{merge3, merge_equation_records, record_field};
pub use reconcile::{
    compare_for_reconcile, compare_record_for_reconcile, reconcile_merge, reconcile_record_merge,
};
pub use semantic::{semantic_form, semantic_hash, semantically_equal};
